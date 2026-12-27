# Rotina V330 · justificativas do B2C

App em [Streamlit](https://streamlit.io) que lê a planilha V330 (aba **Export**, pedidos do B2C) e preenche **Justificativa** e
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

A planilha e o certificado SSL (caminho relativo) são lidos da pasta do projeto.

**App em Flask (ao lado do Streamlit).** As mesmas telas, com as mesmas regras (`regras.py`), consultas, conexão e
`.env` do Streamlit. Os dois podem ficar abertos ao mesmo tempo:

```bat
.venv\Scripts\python.exe app_flask.py      &rem  http://localhost:5000
```

- Roda no **waitress** (servidor que funciona bem no Windows), com várias pessoas ao mesmo tempo. Por padrão só
  este computador acessa; `FLASK_HOST=0.0.0.0` no `.env` abre para a rede (e `FLASK_PORT` troca a porta).
- **Visual:** menu lateral, cartões, abas em pílula, área de arrastar arquivo e tema **claro ou escuro** (botão no
  canto do menu; começa no tema do Windows). O menu lateral recolhe e expande (seta ao lado do nome). As tabelas
  cabem na largura da tela, sem rolar para o lado; em tela estreita, cada linha vira um cartão. Não usa nada da internet: funciona na rede da empresa.
- **Planilha tratada:** envie a planilha, use a da pasta do projeto ou a **planilha de teste**; as regras rodam em segundo plano, com
  barra de andamento (uma etapa por aba). Depois, as abas **Tabela B2C**, **Tabela ECOM PERSONA**, **Tabela B2B** e
  **Agrupamentos**. Nas tabelas, filtros por coluna (lista de valores com busca; *+ Coluna*
  acrescenta outras; cada filtro ativo vira uma etiqueta com ×), os números de linhas, sem justificativa, com
  justificativa e Packed, e o **Baixar Excel** com as três abas (a aberta sai filtrada). A mesma planilha enviada de
  novo em até 10 min não consulta o banco outra vez.
- **Consultar orders:** uma aba por consulta, cada uma com a sua caixa de orders ou arquivo. A consulta roda em segundo plano, em lotes
  de 500, com barra de andamento; cada lote fica em cache por 10 min e o resultado fica disponível por 1 h. Cada aba
  lembra a última consulta feita nela.
- As tabelas mostram até 2.000 linhas (o **Baixar Excel** traz todas), com **filtro** por texto e **ordenação**
  clicando no cabeçalho.

## Configuração (.env)

Copie o `.env.example` para `.env` e preencha. O `.env` **nunca** vai para o git.

| Variável | Para que serve |
|---|---|
| `DB_USER`, `DB_PASS` | Usuário e senha do MySQL do Manhattan. Use um usuário só com `SELECT`. |
| `DB_HOST` | Endereço do servidor MySQL (obrigatório). |
| `DB_PORT` | Porta (padrão 3306). |
| `DB_SSL_CA` | Certificado SSL. Sem a variável, usa o `azure-mysql-ca.pem` da pasta do projeto; vazia (`DB_SSL_CA=`), conecta sem SSL (banco local de teste). Escreva **sem aspas** (`DB_SSL_CA=C:/certificados/azure-mysql-ca.pem`); caminho relativo vale a partir da pasta do projeto. O app também tira aspas que sobrarem e aceita `\` ou `/`; se o arquivo não existir, avisa qual caminho procurou. Evite `""...""`: o dotenv não entende e ignora a linha. |

O certificado da Azure (`azure-mysql-ca.pem`) fica na pasta do projeto e também não vai para o git.

## Planilha de entrada

Envie a planilha do dia no campo **Planilha de entrada**, no topo do app. O nome do arquivo não importa: o app lê a aba
**Export** e confere se ela tem as colunas usadas (abaixo); se faltar a aba ou alguma coluna, a tela diz o quê. Sem
upload, o app usa `Base Justificativa peças.xlsx` da pasta do projeto, se existir. A aba Export traz tudo junto e o app
separa pela coluna `SLA`:

| Aba | SLA |
|---|---|
| **B2C** | ECOM PURE, ECOM PP e SAC. |
| **ECOM PERSONA** | ECOM PERSONA, com as mesmas regras do B2C. Se não houver nenhuma, a aba sai vazia (só o cabeçalho). |
| **B2B** | Todo o resto, com as regras do B2C menos duas diferenças (abaixo). |

No **B2B** mudam:

- Allocated com tarefa aberta PACK = **Atraso operacional - Packing auditoria** (no B2C e ECOM PERSONA é *Packing putwall*).
- A coluna **Análise** do Packed usa a fórmula SE do B2B (`packed.formula_b2b`), que olha só a order, nesta ordem:
  status mínimo Allocated ou Packing → *Em operação*; Loaded ou Packed → *Pedido Finalizado*; PIN = Com PIN →
  *Validar PIN*; mínimo Released e máximo diferente → *Shortage*; Cancelled → *Pedido Cancelado*; mínimo e máximo
  Released → *Gerar*; sem NF → *Sem Nota*; o resto → *Pedido Finalizado*. Com PIN = destino em AM, AP, RR, RO ou AC
  (`DESTINATION_ADDRESS_STATE` da order, como na query de deliveries).
- Nas linhas **Packing** do B2B, a coluna **Análise** recebe o **local atual dos cartons** da order:
  `CURRENT_LOCATION_ID` e `CURRENT_LOCATION_TYPE` da `ppk_olpn`, ligada pela order, sem os cartons cancelados. Por
  exemplo, *AUD-01 (PACK STATION)*; com vários cartons, os locais distintos juntos por " / "; carton sem local =
  *Sem local*; order sem carton no banco = *Sem OLPN no banco*.

Colunas usadas:

| Coluna | Uso |
|---|---|
| `Order` | Número do pedido (delivery). |
| `SLA` | Separa B2C, ECOM PERSONA e B2B (acima). |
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
| Allocated | Tarefa aberta mais recente é PACK | Atraso operacional - Packing putwall (B2B: Packing auditoria) | DHL |
| Cancelled | | Pedido de Cancelamento | Adidas |
| Shortage | | Shortage | DHL |
| Released | | (regra pendente) | |

**Shortage no carton (coluna Shortage OLPN, só informativa, nas três abas).** Nas linhas Shortage e Released, o app
olha os cartons (OLPN) da order que tiveram shortage (`ppk_olpn_detail` com `SHORTED_QUANTITY` > 0, ou o
`SHORTED_OLPN_ID` da linha da order) e as linhas (itens) deles. São duas consultas leves, em lotes de 500 orders:
primeiro só os cartons com shortage (pela order, com UNION), depois os totais de cada carton já somados no banco
(uma linha por carton, não uma por item), com limite de 1 min por consulta.

| Resultado | Quando |
|---|---|
| Inventário (item picked/picking) | Algum item do carton foi separado (`PICKED_QUANTITY` > 0) ou está em Picking (6800) / Picked (7000) |
| Shortage total (a gente roda) | Nenhum item separado e todas as peças do carton cortadas |
| Shortage parcial (sem picking) | Cortou só parte das peças, sem nada separado |
| Sem shortage no carton | O banco não tem carton com shortage para a order |

Com mais de um carton: Inventário se algum for Inventário; total só se todos forem total.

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
- **Criteria Order:** nos Packed que vão para a Análise, a Criteria da última atividade da order no activity tracking
  (últimos 7 dias, pelo `ORDER_ID`). Fica vazia se a order não tem atividade.

## Telas

- **Tabela Ecom:** os pedidos B2C com as colunas calculadas. Filtros na barra lateral, por qualquer coluna, e os
  números de linhas, pedidos sem justificativa e Packed.
- **Tabela Persona** e **Tabela B2B:** o mesmo para os pedidos ECOM PERSONA e B2B (cada uma com filtros próprios).
- O botão **Baixar Excel** das tabelas gera uma planilha sem a coluna do índice, com as abas **B2C**, **ECOM PERSONA** e
  **B2B**, todas com as regras aplicadas (a da tela aberta sai com os filtros).
- **Agrupamentos:** Justificativa × SLA, e Cliente × Tipo em pedidos e em peças, numa aba para cada: B2C, ECOM PERSONA e B2B.
- **Consultar orders:** **não depende da planilha**: abre e consulta mesmo sem planilha nenhuma. Uma aba para cada
  consulta, cada uma com a **sua caixa de orders** (uma por linha, ou separadas por vírgula ou espaço) **ou um
  arquivo** (Excel/CSV pela coluna *Order*, ou a primeira coluna; ou TXT), o seu botão **Consultar** e o seu **Baixar
  Excel**. Até 30.000 orders: acima de 500, o app consulta **em lotes de 500** (barra de andamento) e junta os
  resultados numa tabela só; cada lote fica em cache por 10 min. Tudo só leitura; lote ou consulta que falhar vira
  aviso e o resto segue. Cada aba mostra uma tabela por order e o detalhe:

  | Aba | O que traz |
  |---|---|
  | Packed | os cartons das deliveries com **os dois IFs**; por order, a **Análise** do IF que vale para ela (B2C para os clientes Ecom: Meli, Magalu, Netshoes, Centauro, Dafiti, Ecom Regular/Persona, SAC; B2B para o resto), status, NF, PIN e Criteria da order |
  | Packing B2B | o **local atual** (current location) dos cartons da order, que é a Análise das linhas Packing do B2B |
  | Marketplace | os cartons Ecom de 7000 a 7800 (etiquetas, Danfe, NF, minutos parado) e a regra *Sem Marketplace* |
  | Pick/Pack | as tarefas PICK/PACK e PACK em aberto e a justificativa que a mais recente dá no Allocated |
  | Activity tracking | o passo a passo dos últimos 7 dias e, por order, a última atividade, o último local e a última Criteria |
  | Shortage OLPN | os cartons com shortage (totais por carton) e o resultado por order |
  | Cliente | `sql/cliente_order.sql`: Cliente, SLA e Canal, com os campos de onde saem; e *Orders por cliente* |

  Order que o banco não tem sai como *Não achado no banco* (ou *Sem ...*, conforme a aba).
- A planilha (upload ou a da pasta) só é lida nas páginas de tabela e de agrupamentos, e as regras ficam em cache
  por 10 min: trocar de página não refaz. A planilha enviada vale para todas as páginas até clicar **Usar a da pasta**.

## Estrutura do projeto

```
rotina_01.py      o app Streamlit (as telas)
app_flask.py      o app Flask (as telas); templates/ e static/ são o HTML, o CSS e o JavaScript dele
regras.py         a planilha tratada: leitura, separação por SLA, regras, agrupamentos e Excel (usado pelos dois apps)
banco.py          a conexão com o banco e o certificado SSL (usado pelos dois apps)
packed.py         as regras do Packed: consulta de cartons, consulta de deliveries e a fórmula SE
banco_teste.py    popula um MySQL local de teste com dados inventados (ver abaixo)
consultas.py      a página Consultar orders: uma função por consulta (arquivos da pasta sql/ e as do packed.py)
sql/cliente_order.sql  Cliente, SLA e Canal de cada order (aba Cliente)
exemplos/planilha_teste.xlsx  planilha de teste com dados INVENTADOS (428 linhas, todas as regras); planilha_teste.py gera de novo
requirements.txt  dependências (versões fixas)
.env.example      modelo do .env
```

## Banco de teste

Para testar sem acesso ao banco do Manhattan, suba um MySQL local no Docker e popule com `banco_teste.py`. Ele cria as
tabelas que o app consulta, com as ordens da planilha e status inventados (semente fixa: sempre os mesmos dados).
As ordens vêm da planilha real (se estiver na pasta) e da **planilha de teste** (`exemplos/planilha_teste.xlsx`,
orders 9xxxxxxxx no B2C e 8xxxxxxxxx no B2B), então a planilha de teste passa por todas as regras com o banco de
teste. Para gerá-la de novo: `.venv\Scripts\python.exe planilha_teste.py`.

```powershell
docker run -d --name rotina-v330-mysql-teste -p 127.0.0.1:3307:3306 -e MYSQL_ROOT_PASSWORD=teste `
  -e MYSQL_USER=teste -e MYSQL_PASSWORD=teste mysql:8.0 --default-authentication-plugin=mysql_native_password
.venv\Scripts\python.exe banco_teste.py
$env:DB_USER='teste'; $env:DB_PASS='teste'; $env:DB_HOST='127.0.0.1'; $env:DB_PORT='3307'; $env:DB_SSL_CA=''
.venv\Scripts\streamlit.exe run rotina_01.py
```

As variáveis do terminal têm prioridade sobre o `.env`, que fica intacto. Para remover: `docker rm -f rotina-v330-mysql-teste`.

## Segurança

- **Fora do git:** o `.env` (senha e servidor do banco), o certificado (`*.pem`), as planilhas (`*.xlsx`, com dados de
  pedidos) e o `.venv` estão no `.gitignore`.
- **Banco:** use um usuário do MySQL só com `SELECT`.
