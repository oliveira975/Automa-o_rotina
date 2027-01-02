# Rotina V330 · justificativas dos pedidos

App em [Flask](https://flask.palletsprojects.com) que lê a planilha V330 (aba **Export**), cruza com o banco do Manhattan
(MySQL) e preenche **Justificativa** e **Responsável** dos pedidos fora do prazo, em B2C, ECOM PERSONA e B2B.

- **Só leitura no banco:** o app só faz `SELECT`. A planilha enviada também não é alterada.
- **Não sobrescreve:** a linha que já tem Justificativa ou Responsável na planilha fica como está.

**Deu erro?** Vá direto para [Erros e como consertar](#erros-e-como-consertar).

## Sumário

- [Como abrir o app](#como-abrir-o-app)
- [Gerar o .exe](#gerar-o-exe)
- [Uso no dia a dia](#uso-no-dia-a-dia)
- [Erros e como consertar](#erros-e-como-consertar)
- [Destravar na emergência: qual linha comentar](#destravar-na-emergência-qual-linha-comentar)
- [Configuração (.env)](#configuração-env)
- [Planilha de entrada](#planilha-de-entrada)
- [Regras](#regras)
- [Telas](#telas)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Banco de teste](#banco-de-teste)
- [Segurança](#segurança)

## Como abrir o app

**Na primeira vez, em cada computador:**

1. Instale o **Python 3.14** ([python.org/downloads](https://www.python.org/downloads/)).
2. Copie o `.env.example` para `.env` e preencha usuário, senha e servidor do banco.
3. Ponha o certificado `azure-mysql-ca.pem` na pasta do projeto. Ele e o `.env` não vêm do GitHub.

**Todo dia:** conecte na rede da empresa e dê dois cliques no `iniciar.bat`. Ele abre o app em http://localhost:5012. Na
primeira vez, ele instala os pacotes que faltarem, o que leva alguns minutos. Para parar, feche a janela preta do app.

**Para atualizar:** feche o app, rode `git pull` na pasta e abra de novo.

O `.venv` é opcional: se a pasta existir, o atalho usa o Python dela. Para criar e abrir à mão:

```bat
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app_flask.py
```

## Gerar o .exe

O `.exe` abre o app num computador **sem Python**. Ele é gerado à parte, com dois cliques no `gerar_exe.bat`.

**No computador que vai gerar** (precisa de Python 3.14 e internet; o `.env` não é necessário):

1. Baixe o projeto com `git clone` ou `git pull`.
2. Dê dois cliques no `gerar_exe.bat`. Ele instala os pacotes e o PyInstaller e leva alguns minutos.
3. O resultado é um arquivo só: `dist\Rotina_V330.exe`.

**No computador que vai usar**, deixe na **mesma pasta**:

- `Rotina_V330.exe`
- `.env`, com o usuário e a senha do banco
- `azure-mysql-ca.pem`

Dois cliques no `.exe` abrem o app no navegador. A pasta `salvas/` é criada ao lado dele. Para parar, feche a janela preta.

- **A senha não entra no `.exe`.** Quem receber o `.env` junto recebe a senha do banco.
- **Mudou o código?** O `.exe` não se atualiza sozinho, nem com `git pull`: gere de novo. Vale também para as linhas que
  você comentar na [emergência](#destravar-na-emergência-qual-linha-comentar).

| O que aparece | Como consertar |
|---|---|
| *Não achei o .env* | Ponha o `.env` na pasta que a mensagem mostra, ao lado do `.exe`. |
| *O dist\Rotina_V330.exe esta aberto* (ao gerar) | Feche a janela do app e rode o `gerar_exe.bat` de novo. |
| O Windows ou o antivírus bloqueia o `.exe` | É comum em `.exe` sem assinatura digital. Peça a liberação para a TI. Enquanto isso, use o `iniciar.bat`. |
| Demora para abrir | É normal: a cada abertura ele se descompacta numa pasta temporária. |

## Uso no dia a dia

1. **Planilha tratada:** envie a planilha do dia e espere a barra terminar.
2. Filtre por *(vazio)* em Justificativa para ver o que falta e preencha na própria tela.
3. **Baixar Excel** ou **Ver na Agregação** para os totais.
4. Dúvida numa order? **Consultar orders** mostra o que o banco tem dela.

## Erros e como consertar

**Antes de mexer no código**, tente nesta ordem:

1. Veja se está na rede da empresa.
2. Feche a janela do app e abra de novo pelo `iniciar.bat`. O app guarda resultados por 10 minutos: sem reabrir, a mesma
   planilha pode voltar com o mesmo aviso.
3. Teste só a conexão. Abra o terminal na pasta do projeto e rode (sem `.venv`, troque o começo por `py -3.14`):

   ```bat
   .venv\Scripts\python.exe -c "import banco; banco.criar_engine().connect(); print('Conectou')"
   ```

   Se aparecer **Conectou**, a rede, a senha e o certificado estão certos, e o problema é outro. Se não, a última parte da
   mensagem está na tabela abaixo.

### Ao abrir o app

| O que aparece | Causa | Como consertar |
|---|---|---|
| *Nao achei o Python* | O Python não está instalado. | Instale o Python 3.14 e abra o `iniciar.bat` de novo. |
| *Nao consegui instalar os pacotes* | Sem internet, ou a rede bloqueia o `pip`. | Tente em outra rede. Só é preciso na primeira vez ou quando o `requirements.txt` muda. |
| *Nao achei o .env* | Falta o arquivo de senha. | Copie o `.env.example` para `.env` e preencha. |
| *A porta 5012 ja esta em uso* | O app já está aberto, ou outro programa usa a porta. | Use o que já está aberto. Se não for ele, veja [como trocar a porta](#trocar-a-porta). |
| *O app da porta 5012 nao respondeu* | O app fechou com erro ao iniciar. | Abra a janela *Rotina V330* na barra de tarefas: o erro está nas últimas linhas. |
| `ModuleNotFoundError: No module named '...'` | Falta um pacote. | `.venv\Scripts\python.exe -m pip install -r requirements.txt` |
| `SyntaxError` ou `IndentationError` | Uma linha do código foi editada errado. | O erro diz o arquivo e a linha. Corrija ou [desfaça](#desfazer-o-que-você-mudou). |

### Conexão com o banco

| O que aparece na mensagem | Causa | Como consertar |
|---|---|---|
| `2003: Can't connect` ... `Errno 10060` | O servidor não respondeu: quase sempre é estar **fora da rede da empresa**. | Conecte na rede ou VPN. Se já está nela, peça para a TI verificar o acesso à porta 3306. |
| `2003: Can't connect` ... `getaddrinfo failed` | O endereço do servidor está errado, ou sem internet. | Confira o `DB_HOST` no `.env`. |
| `2003: Can't connect` ... `Errno 10061` | O servidor recusou: porta errada. | Confira o `DB_PORT` no `.env` (o normal é 3306, ou sem a linha). |
| `1045` ... `Access denied` | Usuário ou senha errados, ou a senha mudou. | Confira `DB_USER` e `DB_PASS` no `.env`. |
| `1142` ... `command denied` | O usuário não tem acesso àquela tabela. | Peça `SELECT` na tabela que a mensagem cita. Até lá, [desligue a consulta](#destravar-na-emergência-qual-linha-comentar). |
| `1146` ... `doesn't exist` ou `1054` ... `Unknown column` | A tabela ou a coluna mudou no Manhattan. | Corrija o nome no `packed.py`. Até lá, [desligue a consulta](#destravar-na-emergência-qual-linha-comentar). |
| `3024` ... `maximum statement execution time exceeded` | A consulta passou de 1 minuto: banco lento. | Espere alguns minutos e reabra o app. |
| *Certificado SSL não encontrado* | Falta o `azure-mysql-ca.pem`. | Copie o arquivo para o caminho que a mensagem mostra. |
| *Não consegui tratar ...: 'DB_USER'* (ou `'DB_PASS'`, `'DB_HOST'`) | Falta essa linha no `.env`. | Preencha a linha e reabra o app. |

### Planilha

| O que aparece | Causa | Como consertar |
|---|---|---|
| *Worksheet named 'Export' not found* | A aba não se chama **Export**. | Renomeie a aba para `Export`. |
| *a aba Export não tem as colunas: ...* | Falta uma coluna, ou ela mudou de nome. | Ajuste o cabeçalho na planilha para o nome da mensagem, igual até no acento. |
| *File is not a zip file* | O arquivo não é `.xlsx` de verdade (é `.xls`, `.csv` ou está corrompido). | Abra no Excel e salve como **Pasta de Trabalho do Excel (.xlsx)**. |
| *não tem a coluna "Data NF"* (aviso) | Sem essa coluna, *Sem nota* e *Impacto de nota* dos Packed não rodam. | Exporte com a coluna. O resto funciona normalmente. |
| *ela está sem nenhuma justificativa* (na Agregação) | Foi enviada a planilha do dia, ainda sem tratar. | Trate em **Planilha tratada** e use **Ver na Agregação**. |

### Telas e resultados

| O que acontece | Causa | Como consertar |
|---|---|---|
| *Uma consulta não respondeu e a regra dela não foi aplicada* | Uma consulta **opcional** falhou. O resto está certo. | O fim do aviso diz qual. Reabra o app e envie de novo. |
| *A planilha não está mais aberta* ou *Outra planilha foi aberta* | Outra guia abriu outra planilha. | Recarregue a página. As edições já gravadas estão em **Planilhas salvas**. |
| *Não consegui gravar na pasta salvas* ou `WinError` com `salvas` | Disco cheio ou pasta sem permissão. | Libere espaço ou a permissão da pasta `salvas/`. |
| *Internal Server Error* | Erro não previsto. | Veja as últimas linhas na janela do app: a última que cita um arquivo do projeto mostra onde foi. |
| Muitas linhas com *Sem cliente* ou *Não achado no banco* | As orders não estão no banco, ou a consulta foi desligada. | Confira uma em **Consultar orders**. |
| **RFCM** ou **Held for CM** parece errado | A tarefa pode não estar na tabela que o app usa. | **Consultar orders > Pick/Pack**, tabela *Order, OLPN e Task*, e compare com o Manhattan. |
| A mudança no código não fez efeito | O app lê o código só ao abrir. | Feche a janela e abra de novo. |

### `git pull` não funciona

| O que aparece | Como consertar |
|---|---|
| *Your local changes ... would be overwritten by merge* | Você mudou um arquivo que também mudou no GitHub. Guarde a sua mudança com `git stash` e rode `git pull`. Para trazê-la de volta: `git stash pop`. |

## Destravar na emergência: qual linha comentar

Use só quando uma consulta está com defeito e você precisa da planilha **agora**. Se o problema é a rede ou a senha,
conserte a conexão: comentar linhas faz sair uma planilha incompleta.

**Como fazer:**

1. Abra o `regras.py`, ache a linha pelo número ou procure o texto com `Ctrl+F`. Os números valem para esta versão: se o
   arquivo mudar, confie no texto.
2. Ponha `# ` na frente da linha e escreva a linha nova **logo abaixo, com os mesmos espaços no começo**.
3. Salve, feche o app e abra de novo.
4. Quando o banco voltar, [desfaça](#desfazer-o-que-você-mudou).

Exemplo, com a consulta de cliente:

```python
    # clientes = _clientes(engine, df['Order'].unique().tolist())
    clientes = packed.clientes(None, [])
```

### Consultas que travam tudo

Se uma destas falha, a tela mostra *Não consegui tratar...* e a planilha não sai. A mensagem traz a consulta inteira; a
palavra da primeira coluna diz qual é.

| A mensagem contém | Linha do `regras.py` para comentar | Escreva no lugar | O que se perde |
|---|---|---|---|
| `TYPE_ID IN ('PICK/PACK', 'PACK')` | **113** `tasks = packed.tarefa_mais_recente(...)` | `tasks = packed.tarefa_mais_recente(packed.tarefas_abertas(None, []))` | Picking e Packing dos Allocated. **Troque também a linha 155** (tabela de baixo), senão orders em Picking podem sair como RFCM ou Held for CM. |
| `THEN 'Meli'` | **118** `clientes = _clientes(...)` | `clientes = packed.clientes(None, [])` | O cliente: todos ficam *Sem cliente*. |
| `qty_etiqueta` | **175** `cartons_packed = _cartons(...)` | `cartons_packed = packed.cartons(None, [])` | *Sem Marketplace*. Algumas dessas orders podem sair como *Impacto de nota*. |
| `SINGLE_UNIT_ORDER` | **187** `deliv, criteria_order, erro_criteria = _deliveries(...)` | `deliv, criteria_order, erro_criteria = pd.DataFrame(), {}, None` | A coluna Análise dos Packed: todos ficam *Não achado no banco*. |

### Consultas que só dão aviso

Estas não travam. Desligue só se estiverem demorando ou se o aviso atrapalhar.

| Consulta | Linha do `regras.py` para comentar | Escreva no lugar | O que se perde |
|---|---|---|---|
| RFCM e Held for CM | **155** `cm, erro_cm = _falta_cm(...)` | `cm, erro_cm = {}, None` | Essas duas justificativas: as orders ficam vazias. |
| Activity tracking (`B2C_LABEL`) | **79** `return packed.com_criteria(...), ...` | `return d, {}, None` | A Criteria da order e parte das *Impressoras PutWall*. |
| Local da OLPN (Packing do B2B) | **198** `local, erro_local = _local_olpn(...)` | `local, erro_local = {}, 'desligado'` | O local na Análise dos Packing do B2B. O aviso continua, com a palavra *desligado*. |

**Sem banco nenhum:** troque as linhas **113, 118, 155, 175, 187 e 198**. A planilha sai só com as regras que não usam o
banco: Cancelamento, Divergência, Shipped, Loaded, Cancelled, Shortage, Sem nota e Impacto de nota.

### Desligar uma regra

Para uma regra parar de preencher, comente a linha dela no `regras.py`. Aqui não é preciso escrever nada no lugar, menos
onde a tabela diz `pass`. As orders seguem para as próximas regras.

| Regra | Linha |
|---|---|
| Pedido de Cancelamento, pelo Detalhe_Analise | 143 |
| Pedido de Divergência | 144 |
| Shipped → Issue de Interface | 146 |
| Loaded → Impacto de nota | 148 |
| Cancelled → Pedido de Cancelamento | 159 |
| Shortage | 161 |
| Packed → Sem nota | 171, e escreva `pass` no lugar |
| Packed → Sem Marketplace | 176 e 177 (as duas) |
| Packed → Impacto de nota | 182 |

Para desligar Picking ou Packing (150 e 151), troque também a linha 155, pelo mesmo motivo da tabela acima.

### A pasta `salvas/` não grava

Se a planilha não sai por causa da pasta `salvas/`, comente no `app_flask.py` a linha **207**,
`edicao.salvar({**p, "fim": time.time()})`. A planilha abre e o Excel baixa, mas **as edições na tela não funcionam** e ela
não aparece em Planilhas salvas.

### Trocar a porta

No `iniciar.bat`, troque `5012` pela porta nova nas linhas **36, 37 e 38**. Ao abrir pelo atalho, a `FLASK_PORT` do `.env` não
vale: quem manda é o `iniciar.bat`.

### Desfazer o que você mudou

Veja o que mudou e depois volte o arquivo ao último commit:

```bat
git diff
git restore regras.py
```

O `git restore` apaga as mudanças do arquivo que ainda não têm commit: veja o `git diff` antes. Se mexeu em outro arquivo,
troque o nome.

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

Envie a planilha do dia em **Planilha tratada**. O nome do arquivo não importa: o app lê a aba **Export** e confere as
colunas (abaixo); se faltar alguma, a tela diz qual. O botão *Usar a da pasta do projeto* lê o arquivo
`Base Justificativa peças.xlsx`, se ele estiver na pasta. O app separa as linhas pela coluna `SLA`:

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
| Allocated | Tarefa aberta mais recente é PICK/PACK | Atraso Operacional - Picking | Dhl |
| Allocated | Tarefa aberta mais recente é PACK | Atraso operacional - Packing putwall (B2B: Packing auditoria) | Dhl |
| Allocated | Sem PICK/PACK e sem PACK abertas, e a order **não tem OLPN** (Ready for CM) | Atraso operacional - RFCM | Dhl |
| Allocated | Sem PICK/PACK e sem PACK abertas, e alguma **OLPN** da order **não tem tarefa** | Atraso operacional - Held for CM | Dhl |
| Cancelled | | Pedido de Cancelamento | Adidas |
| Shortage | | Shortage | Dhl |
| Released | | (regra pendente) | |

OLPN e tarefa canceladas (9000) não contam. Ficam sem justificativa a Allocated que não está no banco e a que tem, em
todas as OLPNs, tarefa que não é PICK/PACK ou PACK aberta (por exemplo, já concluída). A tarefa é ligada pela `OLPN_ID`. Se a consulta não responder, a tela avisa e
essas duas regras não rodam.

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
- **Type:** a tarefa aberta mais recente dos pedidos Allocated (PICK/PACK ou PACK). Se duas foram criadas no mesmo
  horário, fica PICK/PACK.
- **Criteria Order:** nos Packed que vão para a Análise, a Criteria da última atividade da order no activity tracking
  (últimos 7 dias, pelo `ORDER_ID`). Fica vazia se a order não tem atividade.

## Telas

- **Planilha tratada:** envie a planilha, use a da pasta do projeto ou a **planilha de teste**; as regras rodam em segundo plano, com
  barra de andamento (uma etapa por aba). Depois, as abas **Tabela B2C**, **Tabela ECOM PERSONA**, **Tabela B2B** e
  **Agrupamentos**. Nas tabelas, filtros por coluna (lista de valores com busca; *+ Coluna*
  acrescenta outras; cada filtro ativo vira uma etiqueta com ×), os números de linhas, sem justificativa, com
  justificativa e Packed, e o **Baixar Excel** com as três abas (a aberta sai filtrada). A mesma planilha enviada de
  novo em até 10 min não consulta o banco outra vez.
- **Resumo do dia:** envie a planilha do dia, mesmo sem as colunas de justificativa. Os agrupamentos da
  planilha aparecem na hora; as mesmas regras da Planilha tratada rodam em segundo plano (com o banco) e entram os de
  Justificativa × SLA e × Status, Responsável × SLA, Análise × SLA e Cliente × Status. Se o banco não responder, ficam os
  da planilha. Abas Geral, B2C, ECOM PERSONA e B2B, em pedidos ou em peças: Status × SLA, Canal × Status, Data base × Status,
  Detalhe da análise × Status e Mono/Multi × Status. Usa a aba Export ou, se não houver, a primeira com `Order`, `SLA` e
  `Status`; as outras colunas são opcionais. O **Baixar Excel** traz todas as tabelas.
- **Agregação:** os mesmos agrupamentos, com os seus ajustes. Trate a planilha em *Planilha tratada*, baixe o
  Excel (sem filtro), ajuste as justificativas e envie o arquivo aqui. O app junta as três abas e só agrupa: não consulta
  o banco nem preenche o que ficou vazio. Nela os atrasos operacionais aparecem só com o que vem depois do `-`
  (*Atraso Operacional - Picking* vira *Picking*), na tela e no Excel.
- **Editar no navegador** (na Planilha tratada): `Justificativa` e `Responsavel` são editáveis como no Excel
  (digitar, Enter/Tab, seleção com Shift ou arrastando, Ctrl+C/V, Ctrl+D, Delete, Ctrl+Z). As caixas marcam linhas para
  aplicar a mesma justificativa em todas; o botão **Copiar orders** copia as orders separadas por vírgula (das linhas marcadas
  ou, sem nenhuma marcada, de todo o filtro). Vale qualquer texto: as justificativas
  **fora das regras** ficam guardadas e aparecem como sugestão nas próximas planilhas (dá para adicionar e remover); o
  filtro *(vazio)* mostra as que faltam. As alteradas ficam destacadas, saem no
  **Baixar Excel** e vão para a Agregação pelo **Ver na Agregação**. Cada alteração é gravada na hora na pasta `salvas/`
  (fora do git); reabra por **Planilhas salvas**. O app não apaga essa pasta. Evite duas pessoas na mesma planilha.
- **Consultar orders:** não depende da planilha. Uma aba por consulta, cada uma com a sua caixa de orders ou arquivo
  (Excel/CSV pela coluna *Order*, ou TXT), até 30.000 orders. A consulta roda em segundo plano, em lotes
  de 500, com barra de andamento; cada lote fica em cache por 10 min e o resultado fica disponível por 1 h. Cada aba
  lembra a última consulta feita nela.
- As tabelas mostram até 2.000 linhas (o **Baixar Excel** traz todas), com **filtro** por texto e **ordenação**
  clicando no cabeçalho.
- **Visual:** tema claro ou escuro e menu lateral que recolhe. Não usa nada da internet: funciona na rede da empresa.
- **Na rede:** por padrão só este computador acessa. `FLASK_HOST=0.0.0.0` no `.env` abre para os outros da rede.

**Abas de Consultar orders:**

| Aba | O que traz |
|---|---|
| Packed | os cartons das deliveries com **os dois IFs**; por order, a **Análise** do IF que vale para ela (B2C para os clientes Ecom: Meli, Magalu, Netshoes, Centauro, Dafiti, Ecom Regular/Persona, SAC; B2B para o resto), status, NF, PIN e Criteria da order |
| Packing B2B | o **local atual** (current location) dos cartons da order, que é a Análise das linhas Packing do B2B |
| Marketplace | os cartons Ecom de 7000 a 7800 (etiquetas, Danfe, NF, minutos parado) e a regra *Sem Marketplace* |
| Pick/Pack | as tarefas PICK/PACK e PACK em aberto e a justificativa que a mais recente dá no Allocated; sem tarefa, RFCM ou Held for CM, com a tabela **Order, OLPN e Task** para conferir |
| Activity tracking | o passo a passo dos últimos 7 dias e, por order, a última atividade, o último local e a última Criteria |
| Cliente | `sql/cliente_order.sql`: Cliente, SLA e Canal, com os campos de onde saem; e *Orders por cliente* |

Order que o banco não tem sai como *Não achado no banco* (ou *Sem ...*, conforme a aba).

## Estrutura do projeto

```
app_flask.py      o app (as telas); templates/ e static/ são o HTML, o CSS e o JavaScript dele
regras.py         a planilha tratada: leitura, separação por SLA, regras, agrupamentos e Excel
edicao.py         a edição da planilha tratada no navegador e a gravação em salvas/
banco.py          a conexão com o banco e o certificado SSL
packed.py         as regras do Packed: consulta de cartons, consulta de deliveries e a fórmula SE
banco_teste.py    popula um MySQL local de teste com dados inventados (ver abaixo)
consultas.py      a página Consultar orders: uma função por consulta (arquivos da pasta sql/ e as do packed.py)
sql/cliente_order.sql  Cliente, SLA e Canal de cada order (aba Cliente)
exemplos/planilha_teste.xlsx  planilha de teste com dados INVENTADOS (428 linhas, todas as regras); planilha_teste.py gera de novo
iniciar.bat       inicia o app e abre no navegador
gerar_exe.bat     gera o dist\Rotina_V330.exe com o PyInstaller; exe.py é a entrada dele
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
.venv\Scripts\python.exe app_flask.py
```

As variáveis do terminal têm prioridade sobre o `.env`, que fica intacto. Para remover: `docker rm -f rotina-v330-mysql-teste`.

## Segurança

- **Fora do git:** o `.env` (senha e servidor do banco), o certificado (`*.pem`), as planilhas (`*.xlsx`, com dados de
  pedidos) e o `.venv` estão no `.gitignore`.
- **Banco:** use um usuário do MySQL só com `SELECT`.
