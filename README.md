# FreeMyWallet

**A local, open-source app to get out of debt with a plan, and to check in with any AI chat by copy and paste.**

[![tests](https://github.com/Barucson/FreeMyWallet/actions/workflows/tests.yml/badge.svg)](https://github.com/Barucson/FreeMyWallet/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

*[Leia em português](#português)*

![Dashboard with the sample data](docs/screenshots/dashboard.png)

You write down a plan (income, fixed bills, a monthly allowance and your
debts), record what actually happens, and the app tells you whether you are
on track, ahead or late, and **when you will be debt-free**. When you want a
second opinion, it writes a report you can paste into any AI chat, reads the
answer back and shows exactly what would change. Nothing is applied unless
you approve it.

Everything runs on your computer (`127.0.0.1` only). No account, no cloud,
no API key.

> The screenshots use the built-in **sample data**: a fictitious plan, not a
> real person's finances.

## Features

- **Set up with AI, no forms:** copy the app's instructions into any chat AI
  together with your bank statements, card bills, screenshots or PDFs; paste
  back the JSON it returns and the app shows what it read, the assumptions
  the AI made and your debt-free date before creating anything. The
  step-by-step wizard is still there, and can fine-tune an imported plan.
- **Plan:** income and payday (a fixed day or the N-th business day), fixed
  bills, a monthly allowance split into categories with optional limits,
  and debts:
  - **installments**, such as a credit card with amounts already committed per month;
  - **lump sum**, such as a family loan with no fixed schedule.
- **Priority order** (drag, or use the arrow buttons): the month's installments are paid
  first, then extra money goes to the debts in your order. A lump sum is paid
  down to zero; an installment debt is prepaid from its most distant month.
- **Status at a glance:** 🟢 on track, 🟡 attention, 🔴 off plan. Compared
  with a **baseline** (the projection saved when the plan was made), with
  limits you can configure.
- **Add an entry in ~5 seconds:** allowance spending is the default; there
  are seven other types (income, bill paid, installment paid, lump-sum
  payment, prepayment with discount, new card purchase, balance adjustment).
- **Purchase impact warning:** before saving a new card purchase you see
  *"⚠️ This purchase pushes your payoff from Mar 2027 to May 2027 (+$3,000.00
  in debt)"* and confirm it.
- **Timeline:** remaining debt against the baseline, payments per debt per
  month, and a month-by-month table.
- **Versioned plans:** every change is a new version; restore any old one.
  Several plans, one active at a time.
- **AI review (copy and paste):** a Markdown report for any chat AI, a strict
  feedback format, a before → after diff, and **apply all, part or nothing**.
  Every review is kept in a history.
- **Your data stays yours:** SQLite in `data/`, an automatic backup on every
  start (the 10 newest are kept), and a full JSON export / import.
- **Bilingual interface** (English / Português) and a responsive dark UI
  that works with the keyboard.

## Screens

| | |
|---|---|
| ![Add an entry: new card purchase warning](docs/screenshots/add-purchase-warning.png) **Add**: a new card purchase shows its effect on the payoff before it is saved. | ![Timeline](docs/screenshots/timeline.png) **Timeline**: baseline vs actual and projected, payments per debt. |
| ![Plan](docs/screenshots/plan.png) **Plan**: priority, versions (restore), several plans. | ![Settings](docs/screenshots/settings.png) **Settings**: currency, format, status limits, backup. |

In the light theme (Settings > Appearance, or the moon/sun button):

![Dashboard in the light theme](docs/screenshots/dashboard-light.png)

On a phone:

<p>
  <img src="docs/screenshots/mobile-dashboard.png" alt="Dashboard on a phone" width="260">
  <img src="docs/screenshots/mobile-add.png" alt="Add screen on a phone" width="260">
</p>

## The AI check-in cycle

No API, no key, any AI chat:

1. **Generate the report.** The **AI review** screen builds a Markdown report.
   It starts with `# FREEMYWALLET REPORT v1` and has these sections:
   - instructions and schema for the AI;
   - summary and current allowance cycle;
   - plan vs actual per month;
   - entries since the last review and new card purchases;
   - raw JSON in integer cents.

   The report is copied to the clipboard and saved in `data/reports/`.

   ![Report generated](docs/screenshots/review-report.png)

2. **Paste it into the AI.** It answers in plain words and ends with one
   ` ```json freemywallet-feedback ` block.
3. **Paste the answer back.** The app checks the block against the schema and
   matches names to your plan. It shows every change **before → after**, with
   the new payoff date. You untick what you do not want, then apply or reject.
   Applying creates a new plan version.

   ![Suggested changes](docs/screenshots/review-changes.png)

How the app handles problem answers:
- No block, more than one block, invalid JSON or a wrong field: the answer is
  kept and **nothing** is applied.
- A name that does not exist in your plan: a warning, and only that
  suggestion is skipped.
- The answer is shown as Markdown that cannot run scripts: everything is
  escaped first, and links work only for `http(s)`.

The format is documented in [docs/LLM_FEEDBACK_FORMAT.md](docs/LLM_FEEDBACK_FORMAT.md).

## Getting started

You need **Python 3.11 or newer** ([download](https://www.python.org/downloads/)).

```bash
git clone https://github.com/Barucson/FreeMyWallet.git
cd FreeMyWallet
```

- **Windows:** double-click `start.bat`.
- **Linux / macOS:** `./start.sh`

On the first run the script creates a virtual environment (`.venv`) and
installs the two dependencies (FastAPI and Uvicorn). It then starts the
server on <http://127.0.0.1:8000> and opens the browser. Then either:
- click **Load sample data** to look around, or
- **Create my plan** to start the step-by-step setup.

Manual start: `python -m freemywallet [--port 8000] [--no-browser]`.
The API has interactive docs at `/api/docs`.

### Where your data lives

| Path | What |
|---|---|
| `data/freemywallet.db` | the SQLite database |
| `data/backups/` | a copy taken on every start (newest 10), and before each import |
| `data/reports/` | the AI reports you generated |

`data/` is git-ignored. Set `FREEMYWALLET_DATA_DIR` to keep it elsewhere.
**Settings → Export backup** downloads everything as one JSON file, and
**Import** restores it. Imports are validated first, so a bad file changes
nothing.

## How the numbers work

- Money is always **integer cents**; it is formatted only on screen, with
  `Intl.NumberFormat`.
- **Available for debts** = income − fixed bills − allowance. Each month:
  1. pay the installments due, oldest first;
  2. send the rest to the debts in priority order;
  3. whatever is left stays in the account.

  If the installments cannot be covered, the month has a **deficit**, which
  carries over.
- An installment you did not record counts as **unpaid**: it comes back as
  overdue. Nothing is guessed.
- **Status:**
  - 🔴 more months late than your limit, a deficit, or no payoff within 30 years;
  - 🟡 slightly late, or allowance spending ahead of pace;
  - 🟢 everything else.
- **Business-day payday:** counts Monday to Friday and ignores public
  holidays (a documented limitation).

All the rules, with the reasons behind them, are in [docs/ENGINE.md](docs/ENGINE.md).

## Architecture

```
freemywallet/
  engine/       pure calculation: no I/O, no clock (today is a parameter)
  db/           SQLite schema + migrations, repository, JSON backup
  services/     glue between the database and the engine, one module per subject
  api/          FastAPI routers (thin), one per subject
  security.py   only the app's own page may use the server
  report.py     the AI report (pure)
  feedback.py   reads and validates the AI's answer, builds the diff (pure)
static/         HTML, CSS and vanilla JS modules: no build step, no Node
  vendor/       Chart.js 4.6.3, served locally
  fonts/        Inter and Instrument Serif (OFL), served locally
  icons.svg     Lucide icon sprite (ISC)
locales/        every interface text, en.json and pt-BR.json
tests/          pytest
```

- **Python 3.11+, FastAPI, SQLite** from the standard library (no ORM).
- **Plain HTML/CSS/JS**, Chart.js, fonts and icons vendored, no CDN at runtime: it works offline.
- **Dark and light themes** (or follow the system), keyboard shortcuts (`N` new entry, `g` then `d`/`a`/`t`/`r`/`p`/`s` to move between screens) and undo instead of confirmation dialogs.
- The plan and its baseline are stored as **JSON per version**.
- Small dependency list: `fastapi`, `uvicorn` (and `pytest`, `httpx` for development).

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), including the HTTP API table.

## Tests and checks

```bash
# Windows
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q --cov

# Linux / macOS
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q --cov
```

The tests cover:
- the engine rules, including the acceptance table in `docs/ENGINE.md`;
- storage and every API route;
- plan editing and versions;
- the AI report and feedback parser;
- settings and backup round trips;
- the security rules (foreign hosts, cross-site writes, headers);
- all-or-nothing writes, concurrent writers and migrations.

Coverage must stay at 90% or more, and any warning fails the run.
[CONTRIBUTING.md](CONTRIBUTING.md) lists the other checks (ruff for lint and
format, mypy for types). GitHub Actions runs all of them on every push, and
the tests on Ubuntu and Windows with Python 3.11, 3.13 and 3.14. A macOS
run can be started by hand from the Actions tab. Security reports:
[SECURITY.md](SECURITY.md).

## Roadmap

- Public holidays for the business-day payday rule.
- A screen for goals (the table and API exist already).
- CSV import of bank statements.
- More currencies and number formats in the setup wizard.

## License

[MIT](LICENSE). This is a personal-finance helper, **not financial advice**.

Bundled third-party assets keep their own licenses: Chart.js (MIT), Inter and
Instrument Serif (SIL Open Font License 1.1, see `static/fonts/`), Lucide icons (ISC).

---

## Português

**App local e open source para sair das dívidas com um plano, com análise
por qualquer IA de chat (copiar e colar).**

![Painel com os dados de exemplo](docs/screenshots/dashboard-pt.png)

Você monta o plano (renda, contas fixas, uma cota mensal e as dívidas) e
registra o que acontece. O app mostra se você está no plano, adiantado ou
atrasado, e **quando quita tudo**. Quando quiser uma segunda opinião, ele
gera um relatório para colar em qualquer IA, lê a resposta e mostra o que
mudaria. Nada é aplicado sem a sua aprovação.

Tudo roda no seu computador (só em `127.0.0.1`): sem conta, sem nuvem, sem
chave de API. As imagens usam os **dados de exemplo**, um plano fictício.

### Funcionalidades

- **Montar o plano com IA, sem formulário:** copie as instruções do app para
  qualquer IA de chat junto com extratos, faturas, prints ou PDFs; cole de
  volta o JSON que ela devolver e o app mostra o que leu, o que a IA supôs e a
  data de quitação antes de criar. O assistente passo a passo continua lá e
  pode ajustar o plano importado.
- **Plano:**
  - renda e dia de pagamento (dia fixo ou N-ésimo dia útil);
  - contas fixas;
  - cota mensal por categoria, com limite opcional;
  - dívidas **parceladas** (como o cartão) e de **valor único** (como um
    empréstimo de família).
- **Prioridade** arrastável: as parcelas do mês vêm primeiro e o que sobra
  vai para as dívidas na sua ordem.
- **Status:** 🟢 no caminho, 🟡 atenção, 🔴 fora do plano. A comparação é com
  a **referência (baseline)**, a projeção salva quando o plano foi criado, e
  os limites são configuráveis.
- **Lançar em ~5 segundos:** o gasto da cota é o tipo padrão; há mais 7
  tipos. Antes de salvar uma **compra parcelada**, aparece o aviso *"⚠️ Essa
  compra empurra sua quitação de mar/2027 para mai/2027"* e você confirma.
- **Linha do tempo:** gráficos da referência × realizado/projetado e uma
  tabela mês a mês.
- **Versões do plano:** restaure qualquer versão; tenha vários planos.
- **Análise com IA:**
  1. gere o relatório (copiado e salvo em `data/reports/`);
  2. cole na IA;
  3. traga a resposta de volta e veja o **antes → depois** com a nova data de
     quitação;
  4. aplique tudo, parte ou nada.

  O formato está em [docs/LLM_FEEDBACK_FORMAT.md](docs/LLM_FEEDBACK_FORMAT.md).
- **Seus dados:** SQLite em `data/`, um backup automático a cada
  inicialização (os 10 mais recentes) e exportação/importação completa em
  JSON nas Configurações.
- Interface em **português e inglês**, escura, responsiva e usável pelo teclado.

### Como rodar

Precisa do **Python 3.11 ou mais novo**.

- **Windows:** dois cliques em `start.bat`.
- **Linux / macOS:** `./start.sh`

Na primeira vez, o script cria o `.venv`, instala as dependências, sobe o
servidor em <http://127.0.0.1:8000> e abre o navegador. Depois, escolha:
- **Carregar dados de exemplo**, para conhecer o app;
- **Criar meu plano**, para começar o assistente.

Para os testes: `.venv\Scripts\python -m pip install -r requirements-dev.txt`
e depois `.venv\Scripts\python -m pytest -q` (no Linux/macOS, use
`.venv/bin/python`).

### Como os números funcionam

- Dinheiro sempre em **centavos inteiros**.
- **Disponível** = renda − fixos − cota. A cada mês:
  1. pagam-se as parcelas do mês;
  2. o resto vai para as dívidas na ordem de prioridade;
  3. a sobra fica na conta.
- Parcela não registrada conta como **não paga**.
- O dia útil considera de segunda a sexta, **sem feriados**.

Detalhes em [docs/ENGINE.md](docs/ENGINE.md) (em inglês).

### Licença

[MIT](LICENSE). É uma ferramenta de organização financeira, **não é
recomendação de investimento**. Chart.js (MIT), as fontes Inter e Instrument
Serif (OFL 1.1) e os ícones Lucide (ISC) mantêm as licenças deles.
