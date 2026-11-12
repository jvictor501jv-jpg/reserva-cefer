# Reserva automática — sala de musculação do CEFER

Reserva sozinho a SALA DE MUSCULAÇÃO em https://cefer.reservio.com, de segunda
a sexta, nos horários 08:00, 09:00, 10:00, 11:00, 14:30, 16:00 e 17:00.

Cada horário abre 24 h antes. O GitHub Actions inicia o programa 20 minutos
antes da abertura; ele espera até 1 minuto antes e tenta reservar até
conseguir. A reserva é feita sem conta Reservio, só com nome, sobrenome,
e-mail e telefone.

## Como colocar para rodar

1. Crie um repositório no GitHub (recomendado: público, porque o uso do
   GitHub Actions é gratuito em repositórios públicos; seus dados ficam nos
   segredos, não no código).
2. Envie estes arquivos mantendo as pastas:
   - `reservar.py`
   - `.github/workflows/reservar.yml`
   - `.github/workflows/manter-ativo.yml`
3. No repositório: **Settings → Secrets and variables → Actions → New
   repository secret**. Crie os quatro segredos:

   | Nome | Valor |
   |---|---|
   | `RESERVA_NOME` | seu nome |
   | `RESERVA_SOBRENOME` | seu sobrenome |
   | `RESERVA_EMAIL` | seu e-mail (a confirmação chega nele) |
   | `RESERVA_TELEFONE` | telefone com +55 e DDD, ex. `+5516999999999` |

4. Teste: aba **Actions → Reservar musculação CEFER → Run workflow** e informe
   a data e hora de um treino cuja reserva já esteja aberta ou abra em menos
   de 50 minutos, ex. `2026-11-13 14:30`. Veja o resultado no log da execução.

## Como acompanhar

- Cada reserva feita gera o e-mail de confirmação do Reservio.
- Quando uma execução falha (lotado, site recusou, erro), ela fica vermelha
  na aba Actions e o GitHub avisa por e-mail.

## Como mudar os horários

Edite as linhas `cron` em `.github/workflows/reservar.yml` e a tabela
`AGENDAS` em `reservar.py` (as duas precisam bater). O cron é em UTC:
hora de São Paulo + 3 h, menos 20 minutos de antecedência.

## Como parar

Aba **Actions → Reservar musculação CEFER → ⋯ → Disable workflow**.
