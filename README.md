# Rotina V330 · justificativas do B2C

App em [Streamlit](https://streamlit.io) que lê a planilha V330 (aba **B2C**) e preenche **Justificativa** e
**Responsável** dos pedidos fora do prazo. Ele cruza a planilha com o banco do Manhattan (MySQL) e aplica as regras da
rotina diária. Depois mostra a tabela com filtros e os agrupamentos por SLA, cliente e tipo.

- **Só leitura:** o app só faz `SELECT` no banco. A planilha também não é alterada; o resultado fica na tela.
- **Não sobrescreve:** uma linha que já tem Justificativa ou Responsável na planilha fica como está.

## Sumário

- [Como rodar](#como-rodar)
- [Configuração (.env)](#configuração-env)
- [Planilha de entrada](#planilha-de-entrada)
- [Regras](#regras)
- [Telas](#telas)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Segurança](#segurança)

## Como rodar

Precisa de **Python 3.14** (ver `.python-version`).

```bat
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      &rem e preencha usuário, senha e servidor do banco
.venv\Scripts\python.exe -m streamlit run rotina_01.py
```

Rode de dentro da pasta do projeto: a planilha e o certificado SSL são lidos dela.

## Configuração (.env)

Copie o `.env.example` para `.env` e preencha. O `.env` **nunca** vai para o git.

| Variável | Para que serve |
|---|---|
| `DB_USER`, `DB_PASS` | Usuário e senha do MySQL do Manhattan. Use um usuário só com `SELECT`. |
| `DB_HOST` | Endereço do servidor MySQL (obrigatório). |
| `DB_PORT` | Porta (padrão 3306). |

O certificado da Azure (`azure-mysql-ca.pem`) fica na pasta do projeto e também não vai para o git.

## Planilha de entrada

O app lê `04.12.V330atual.xlsx`, aba **B2C**. Para usar a planilha do dia, salve-a com esse nome na pasta do projeto.

Colunas usadas:

| Coluna | Uso |
|---|---|
| `Order` | Número do pedido (delivery). |
| `SLA` | Só entram **ECOM PURE**, **ECOM PP** e **SAC**. |
| `Status` | Status do pedido (Allocated, Packed, Loaded, Shipped...). |
| `packed`, `Data NF` | Horário do packed e da NF, para as regras do Packed. Sem `Data NF`, as regras do Packed que dependem dela não rodam e a tela avisa. |
| `Detalhe_Analise` | Cancelamento e Divergência Pedido têm justificativa própria. |
| `Justificativa`, `Responsavel` | Só são preenchidas quando estão vazias. |
| `Peças` | Mono (1 peça) ou Multi (mais de 1), e a regra de Impacto de nota. |

## Regras

As regras rodam nesta ordem. Cada uma só preenche o que as anteriores deixaram vazio.

**1. Pelo Detalhe_Analise**

| Detalhe_Analise | Justificativa | Responsável |
|---|---|---|
| Cancelamento | Pedido de Cancelamento | Adidas |
| Divergência Pedido | Pedido de Divergência | Adidas |

**2. Pelo Status**

| Status | Condição | Justificativa | Responsável |
|---|---|---|---|
| Shipped | | Issue de Interface | Adidas |
| Loaded | | Impacto de nota | Adidas |
| Allocated | Tarefa aberta mais recente é PICK/PACK | Atraso Operacional - Picking | DHL |
| Allocated | Tarefa aberta mais recente é PACK | Atraso Operacional - Putwall | DHL |
| Cancelled | | Pedido de Cancelamento | Adidas |
| Shortage | | Shortage | DHL |
| Released | | (regra pendente) | |

**3. Packed, nesta sequência**

1. **Sem nota (Adidas):** a `Data NF` está vazia.
2. **Sem Marketplace (Adidas):** o pedido tem um carton com **2 etiquetas**, transportadora **Meli** ou **Netshoes**,
   NF e Danfe OK e **parado há mais de 1 hora**. Os dados vêm dos cartons no banco (status 7000 a 7800).
3. **Impacto de nota (Adidas):** o pedido ficou **mais de 1 hora Packed sem NF** (`Data NF − packed > 1 h`) e tem **1 peça**.
4. **O resto:** vai para a coluna **Análise** a fórmula SE da planilha, aplicada à consulta de deliveries (posição atual,
   status mínimo e máximo, NF, status do carton e a Criteria da última atividade do carton nos últimos 7 dias). Por
   exemplo: `GP*` → *Em Gaylord's de Expedição*, `PC*`/`PB*` ou Criteria `B2C_LABEL` → *Impressoras PutWall*,
   `PDMRKT` → *Aguardando MKTP*. Se o activity tracking não responder, a tela avisa e a regra B2C_LABEL não roda. Justificativa e Responsável ficam vazios por enquanto. Quando os
   cartons do pedido dão resultados diferentes, eles aparecem juntos, separados por " / ".

**Outras colunas calculadas**

- **Tipo:** Mono (1 peça) ou Multi (mais de 1).
- **Cliente:** Meli, Magalu, Netshoes, Centauro e Dafiti pela referência do pedido; senão Ecom Regular, Ecom Persona,
  SAC ou SAC Persona pelo tipo da order.
- **Type:** a tarefa aberta mais recente dos pedidos Allocated (PICK/PACK ou PACK).

## Telas

- **Tabela Ecom:** todos os pedidos com as colunas calculadas. Filtros na barra lateral, por qualquer coluna, e os
  números de linhas, pedidos sem justificativa e Packed. O botão **Baixar Excel** gera uma planilha sem a coluna do
  índice, com três abas: **B2C** (a tabela da tela, com os filtros), **ECOM PERSONA** e **B2B** (como estão na planilha
  de entrada).
- **Agrupamentos:** Justificativa × SLA, e Cliente × Tipo em pedidos e em peças.

## Estrutura do projeto

```
rotina_01.py      o app: lê a planilha, aplica as regras e monta as telas
packed.py         as regras do Packed: consulta de cartons, consulta de deliveries e a fórmula SE
requirements.txt  dependências (versões fixas)
.env.example      modelo do .env
```

## Segurança

- **Fora do git:** o `.env` (senha e servidor do banco), o certificado (`*.pem`), as planilhas (`*.xlsx`, com dados de
  pedidos) e o `.venv` estão no `.gitignore`.
- **Banco:** use um usuário do MySQL só com `SELECT`.
