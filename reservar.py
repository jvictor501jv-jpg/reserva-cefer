#!/usr/bin/env python3
"""Reserva automática da SALA DE MUSCULAÇÃO do CEFER (cefer.reservio.com).

Cada horário é liberado 24 h antes do início. Este programa é iniciado um
pouco antes da abertura, espera até 1 minuto antes e fica tentando reservar
até conseguir (ou até o horário lotar / o tempo limite acabar).

Usa a reserva SEM conta Reservio (nome, sobrenome, e-mail e telefone), com os
dados lidos de variáveis de ambiente (GitHub Secrets):

    RESERVA_NOME, RESERVA_SOBRENOME, RESERVA_EMAIL, RESERVA_TELEFONE

Qual horário reservar:
    AGENDA  = expressão cron que disparou a execução (preenchida pelo GitHub)
    ALVO    = teste manual, "AAAA-MM-DD HH:MM" (data e hora do treino)

Só usa a biblioteca padrão do Python 3.9+.
"""

import json
import os
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.cookiejar import CookieJar
from zoneinfo import ZoneInfo

SITE = "https://cefer.reservio.com"
BUSINESS_ID = "efeb16af-6b6b-44f1-a5e3-75691573a4ea"
FUSO = ZoneInfo("America/Sao_Paulo")
NOME_EVENTO = "sala de musculacao"  # comparado sem acentos e em minúsculas
ORIGEM = "Booking Page 3.98.3"

# Expressão cron (UTC) do workflow -> horário do treino (hora de São Paulo).
# Precisa bater com .github/workflows/reservar.yml.
AGENDAS = {
    "40 10 * * 0-4": "08:00",
    "40 11 * * 0-4": "09:00",
    "40 12 * * 0-4": "10:00",
    "40 13 * * 0-4": "11:00",
    "10 17 * * 0-4": "14:30",
    "40 18 * * 0-4": "16:00",
    "40 19 * * 0-4": "17:00",
}

COMECAR_ANTES = timedelta(seconds=60)      # começa a tentar 1 min antes de abrir
INSISTIR_DEPOIS = timedelta(minutes=5)     # insiste até 5 min depois de abrir
ESPERA_MAXIMA = timedelta(minutes=50)      # não fica esperando mais que isso

ERRO_FORA_DA_JANELA = "BookingOnEventNotAllowedDueToBookingIntervalException"

Q_EVENTOS = """
query UpcomingEvents($businessId: ID!, $limit: Int, $ignoreFull: Boolean, $from: String, $offset: Int) {
  upcomingEvents(businessId: $businessId, limit: $limit, ignoreFull: $ignoreFull, from: $from, offset: $offset) {
    id name start end freeSpots
  }
}"""

M_CRIAR_PEDIDO = """
mutation SetEventToEventOrderItem($input: SetEventToEventOrderItemInput!) {
  setEventToEventOrderItem(input: $input) {
    order { id state items { ... on EventOrderItem { id state unavailabilityReason } } }
  }
}"""

M_DADOS = """
mutation SetShopperToOrderAndClientToOrderItem($clientInput: SetClientToOrderItemInput!, $shopperInput: SetShopperToOrderInput!) {
  setShopperToOrder(input: $shopperInput) { order { id state } }
  setClientToOrderItem(input: $clientInput) { order { id state } }
}"""

M_CONFIRMAR = """
mutation PlaceOrder($input: PlaceOrderInput!) {
  placeOrder(input: $input) {
    order { id state items { ... on EventOrderItem { id state unavailabilityReason booking { id } } } }
  }
}"""

M_PAGAR_NO_LOCAL = """
mutation PayOrderAtVenue($input: PayOrderAtVenueInput!) {
  payOrderAtVenue(input: $input) { order { id state } }
}"""

_http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def log(msg):
    print(f"[{datetime.now(FUSO):%d/%m %H:%M:%S}] {msg}", flush=True)


def graphql(endpoint, operacao, query, variaveis):
    """Devolve (data, erros). Nunca levanta exceção por erro de rede/HTTP."""
    corpo = json.dumps({"operationName": operacao, "query": query, "variables": variaveis}).encode()
    req = urllib.request.Request(
        f"{SITE}/api/graphql/{endpoint}",
        data=corpo,
        headers={
            "content-type": "application/json",
            "accept": "application/json",
            "origin": SITE,
            "referer": f"{SITE}/events",
            "user-agent": "Mozilla/5.0 (compatible; reserva-cefer/1.0)",
        },
    )
    try:
        with _http.open(req, timeout=20) as resp:
            texto = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # o site devolve 400 em erros GraphQL
        texto = e.read().decode("utf-8", "replace")
    except Exception as e:  # rede, timeout...
        return None, [{"message": f"falha de rede: {e}", "extensions": {"category": "rede"}}]
    try:
        dados = json.loads(texto)
    except ValueError:
        return None, [{"message": f"resposta inesperada: {texto[:200]}", "extensions": {"category": "formato"}}]
    if isinstance(dados, list):
        dados = dados[0] if dados else {}
    return dados.get("data"), dados.get("errors") or []


def categorias(erros):
    return {(e.get("extensions") or {}).get("category", "") for e in erros}


def resumo(erros):
    return "; ".join(f"{(e.get('extensions') or {}).get('category', '?')}: {e.get('message', '')}" for e in erros)


def sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower()


def escolher_alvo(agora, agenda="", alvo=""):
    """Devolve o início do treino a reservar (datetime com fuso) ou levanta ValueError."""
    if alvo:
        return datetime.strptime(alvo.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=FUSO)
    hora = AGENDAS.get(agenda.strip())
    if not hora:
        raise ValueError(f"agenda desconhecida: {agenda!r} (use ALVO para teste manual)")
    h, m = map(int, hora.split(":"))
    amanha = (agora + timedelta(days=1)).date()
    return datetime(amanha.year, amanha.month, amanha.day, h, m, tzinfo=FUSO)


def buscar_evento(inicio):
    de = inicio.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    data, erros = graphql("marketplace", "UpcomingEvents", Q_EVENTOS,
                          {"businessId": BUSINESS_ID, "from": de, "ignoreFull": False, "limit": 60, "offset": 0})
    if erros or not data:
        log(f"Não consegui listar os eventos: {resumo(erros)}")
        return None
    for ev in data.get("upcomingEvents") or []:
        if NOME_EVENTO in sem_acento(ev["name"]) and datetime.fromisoformat(ev["start"]) == inicio:
            return ev
    return None


def dados_pessoais():
    campos = {"RESERVA_NOME": "", "RESERVA_SOBRENOME": "", "RESERVA_EMAIL": "", "RESERVA_TELEFONE": ""}
    for chave in campos:
        campos[chave] = os.environ.get(chave, "").strip()
    faltando = [k for k, v in campos.items() if not v]
    if faltando:
        raise SystemExit("Faltam os segredos: " + ", ".join(faltando))
    return {
        "firstName": campos["RESERVA_NOME"],
        "lastName": campos["RESERVA_SOBRENOME"],
        "email": campos["RESERVA_EMAIL"],
        "phone": campos["RESERVA_TELEFONE"],
    }


def concluir_pedido(pedido_id, item_id, pessoa):
    """Preenche os dados e confirma. Devolve True se a reserva foi concluída."""
    # Mesmo formato que o site envia na reserva sem conta (conferido em 11/11/2026).
    sem_aceite = {"privacyPolicyAcceptedAt": None, "termsAndConditionsAcceptedAt": None}
    vazios = {"address": "", "address2": "", "businessNumber": "", "city": "", "company": "",
              "country": "BR", "taxNumber": "", "vatNumber": "", "zip": ""}
    _, erros = graphql("booking-front", "SetShopperToOrderAndClientToOrderItem", M_DADOS, {
        "shopperInput": {"businessId": BUSINESS_ID, "orderId": pedido_id,
                         "shopper": {**vazios, **pessoa, "reservioConsent": sem_aceite, "shouldSignUp": False}},
        "clientInput": {"businessId": BUSINESS_ID, "orderId": pedido_id, "orderItemId": item_id,
                        "client": {**pessoa, "businessConsent": sem_aceite,
                                   "businessMarketingNotificationsAcceptedAt": ""}},
    })
    if erros:
        log(f"Erro ao enviar os dados pessoais: {resumo(erros)}")
        return False

    data, erros = graphql("booking-front", "PlaceOrder", M_CONFIRMAR,
                          {"input": {"businessId": BUSINESS_ID, "orderId": pedido_id}})
    if erros or not data:
        log(f"Erro ao confirmar a reserva: {resumo(erros)}")
        return False
    estado = data["placeOrder"]["order"]["state"]

    if estado == "WAITING_FOR_PAYMENT":  # reserva gratuita: "pagar no local"
        data, erros = graphql("booking-front", "PayOrderAtVenue", M_PAGAR_NO_LOCAL,
                              {"input": {"businessId": BUSINESS_ID, "orderId": pedido_id}})
        if erros or not data:
            log(f"Erro na etapa final da reserva: {resumo(erros)}")
            return False
        estado = data["payOrderAtVenue"]["order"]["state"]

    log(f"Estado final do pedido: {estado}")
    return estado == "FINISHED"


def main():
    agora = datetime.now(FUSO)
    try:
        inicio = escolher_alvo(agora, os.environ.get("AGENDA", ""), os.environ.get("ALVO", ""))
    except ValueError as e:
        raise SystemExit(f"Não sei qual horário reservar: {e}")

    if inicio.weekday() > 4 and not os.environ.get("ALVO"):
        log(f"{inicio:%d/%m} cai no fim de semana; nada a reservar.")
        return 0
    pessoa = dados_pessoais()

    abertura = inicio - timedelta(hours=24)
    log(f"Alvo: SALA DE MUSCULAÇÃO em {inicio:%d/%m/%Y às %H:%M} (abre {abertura:%d/%m às %H:%M}).")
    if inicio <= agora:
        raise SystemExit("Esse horário já passou.")
    if abertura - agora > ESPERA_MAXIMA:
        raise SystemExit("Ainda falta muito para abrir; execute mais perto da abertura.")

    evento = None
    for _ in range(5):
        evento = buscar_evento(inicio)
        if evento:
            break
        time.sleep(10)
    if not evento:
        log("Não existe evento da sala de musculação nesse dia e horário (feriado? agenda mudou?).")
        return 1
    log(f"Evento encontrado: {evento['name']} ({evento['freeSpots']} vagas livres).")

    comeco = abertura - COMECAR_ANTES
    espera = (comeco - datetime.now(FUSO)).total_seconds()
    if espera > 0:
        log(f"Esperando {espera:.0f}s até 1 minuto antes da abertura...")
        time.sleep(espera)

    limite = max(abertura + INSISTIR_DEPOIS, datetime.now(FUSO) + timedelta(minutes=2))
    tentativa = 0
    ultimo_erro = ""
    while datetime.now(FUSO) < limite:
        tentativa += 1
        data, erros = graphql("booking-front", "SetEventToEventOrderItem", M_CRIAR_PEDIDO, {
            "input": {"businessId": BUSINESS_ID, "eventId": evento["id"], "source": ORIGEM, "spots": 1}})

        if not erros and data:
            pedido = data["setEventToEventOrderItem"]["order"]
            item = pedido["items"][0]
            if item.get("unavailabilityReason"):
                log(f"Horário indisponível: {item['unavailabilityReason']}")
                return 1
            log(f"Reserva liberada na tentativa {tentativa}; confirmando...")
            if concluir_pedido(pedido["id"], item["id"], pessoa):
                log(f"RESERVADO: SALA DE MUSCULAÇÃO em {inicio:%d/%m/%Y às %H:%M}.")
                return 0
            ultimo_erro = "falha ao concluir o pedido"
            time.sleep(2)
            continue

        ultimo_erro = resumo(erros)
        cats = categorias(erros)
        if ERRO_FORA_DA_JANELA in cats:
            # ainda não abriu: consulta mais rápido perto da hora exata
            falta = (abertura - datetime.now(FUSO)).total_seconds()
            time.sleep(0.4 if -20 < falta < 5 else 1.0)
            continue
        if cats & {"rede", "formato"}:
            time.sleep(2)
            continue
        # qualquer outro erro do site (lotado, limite por pessoa etc.): não insistir
        log(f"O site recusou a reserva: {ultimo_erro}")
        return 1

    log(f"Tempo esgotado após {tentativa} tentativas. Último erro: {ultimo_erro}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
