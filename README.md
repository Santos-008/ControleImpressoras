# Controle de Impressoras

Aplicativo desktop para cadastrar impressoras por IP, consultar modelo, número de série e contador total de páginas e exportar relatórios em TXT. A coleta usa SNMP v2c somente para leitura. O cadastro começa vazio.

## Usar no Windows

1. Baixe `Controle-Impressoras-Publico.exe` na seção **Releases**, quando disponível, e coloque-o em uma pasta em que você possa salvar arquivos.
2. Conecte o computador à rede que alcança as impressoras. A coleta requer SNMP v2c habilitado no equipamento e acesso à porta UDP 161.
3. Abra o app, informe o IPv4 da impressora e, se quiser, um nome. Clique em **Cadastrar / atualizar**.
4. Use **Coletar** para a impressora selecionada ou **Coletar todas** para gerar um relatório consolidado.
5. Clique em **Exportar TXT** para salvar o relatório. A pasta padrão é `relatorios`.

O app consulta OIDs fixos para modelo, serial e contador. A compatibilidade depende do que cada impressora publica via SNMP. Para validar um modelo novo, compare o total coletado com o contador no próprio equipamento.

## Comunidade SNMP

Por padrão, o app tenta a comunidade de leitura `public`. Se suas impressoras usam outra comunidade, defina `IMPRESSORAS_SNMP_COMMUNITY` no PowerShell antes de iniciar o aplicativo. O mesmo valor vale para todas as impressoras daquela execução. O app não grava a comunidade no SQLite.

```powershell
$env:IMPRESSORAS_SNMP_COMMUNITY = Read-Host 'Comunidade SNMP de leitura'
.\Controle-Impressoras-Publico.exe
```

## Histórico e backup

O app cria `leituras-impressoras.sqlite3` ao lado do executável ou de `app.py`. **Excluir impressora** tira o IP das próximas coletas e preserva as leituras anteriores. **Salvar backup** grava uma cópia do banco com o cadastro e o histórico. Mantenha bancos, backups, configurações locais e relatórios reais fora do repositório.

## Executar pelo código-fonte

Use o Python 3.13 no Windows. Na pasta do projeto, abra o PowerShell e execute:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Para coletar pelo terminal e gravar o TXT na pasta padrão:

```powershell
.\.venv\Scripts\python.exe app.py --coletar --ip 192.0.2.10 --saida relatorio.txt
```

Substitua o IP de exemplo pelo endereço da sua impressora.

## Gerar o executável

Com o ambiente e as dependências instalados, execute:

```powershell
.\.venv\Scripts\python.exe -m pip install PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name Controle-Impressoras-Publico --collect-all customtkinter --collect-all pysnmp app.py
```

O executável será gerado em `dist\Controle-Impressoras-Publico.exe`.
