# FileFlow — Organizador Inteligente de Arquivos

Organizador de arquivos para o terminal, escrito em Python puro. O FileFlow analisa uma pasta, classifica cada arquivo pela extensão e o move para uma subpasta da categoria correspondente (`Documentos`, `Imagens`, `Vídeos`...), sempre mostrando antes o que será feito e só agindo com a sua confirmação explícita.

## Problema que o projeto resolve

Pastas como `Downloads` e `Área de Trabalho` acumulam centenas de arquivos misturados. Organizá-los à mão é tedioso, e scripts improvisados costumam ser perigosos: sobrescrevem arquivos, apagam conflitos ou agem sem avisar. O FileFlow automatiza a organização com segurança como prioridade: nada é excluído, nada é sobrescrito e nada é movido sem autorização.

## Objetivos

- Organizar automaticamente o primeiro nível de uma pasta em categorias.
- Mostrar uma simulação completa antes de qualquer alteração.
- Proteger os arquivos do usuário contra perda, sobrescrita e operações fora da pasta escolhida.
- Servir como exemplo de código Python modular, tipado, testado e documentado.

## Funcionalidades

- **Simulação (dry run)**: lista os destinos planejados, conflitos de nome e arquivos ignorados, sem alterar nada. Toda organização começa por ela.
- **Organização com confirmação explícita**: é preciso digitar `SIM` depois de ver a pasta que será modificada.
- **Nomes duplicados sem sobrescrita**: `trabalho.pdf` vira `trabalho_1.pdf`, `trabalho_2.pdf`... (comparação sem diferenciar maiúsculas/minúsculas, como no Windows).
- **Revalidação antes de mover**: verifica identidade da pasta e do arquivo, tamanho, data de modificação, inode/dispositivo e quantidade de hard links; alterações após a simulação são bloqueadas.
- **Proteção contra links especiais**: rejeita links simbólicos, junctions e reparse points desconhecidos no caminho selecionado, nas entradas e nas pastas de destino; reconhece placeholders de nuvem conhecidos do Windows.
- **Movimentação sem sobrescrita**: usa `renameat2(RENAME_NOREPLACE)` com descritores de diretório no Linux; no Windows usa renomeação que falha se o destino existir. Os fallbacks validam a identidade da origem antes de remover a entrada original.
- **Detecção de duplicados por conteúdo** (SHA-256), apenas informativa: agrupa por tamanho, calcula o hash só de arquivos de mesmo tamanho e lê em blocos de 1 MiB.
- **Relatórios** no terminal e exportação em JSON (com caminhos relativos à pasta organizada).
- **Histórico de operações** salvo localmente com bloqueio entre instâncias e gravação atômica.
- **Diário de recuperação** durante a organização: em caso de falha ou Ctrl+C, `.fileflow_operation.jsonl` permanece na pasta para permitir conferir o que foi concluído.
- **Proteção de pastas críticas**: raiz do disco, pasta pessoal principal (e suas pastas-mãe), pastas do sistema (Windows, Arquivos de Programas, ProgramData, AppData\Roaming, `/usr`, `/etc`...) e a própria pasta do FileFlow.
- **Arquivos ignorados por segurança**: links simbólicos, arquivos ocultos ou de sistema, downloads incompletos (`.crdownload`, `.part`, `.partial`, `.download`, `.tmp`) e arquivos temporários do Office (`~$documento.docx`).
- Logs técnicos em `logs/fileflow.log`, mantendo a interface limpa.

## Tecnologias utilizadas

Python 3.11+ e somente a biblioteca padrão: `pathlib`, `shutil`, `os`, `hashlib`, `json`, `logging`, `dataclasses`, `tempfile`, `ctypes`, `secrets`, `datetime`, `contextlib` e `unittest` (além de `fcntl` no POSIX ou `msvcrt` no Windows para bloqueio do histórico). Não há dependências externas, conexões de rede, IA ou APIs de terceiros.

## Estrutura de diretórios

```
FileFlow/
├── main.py                    # Ponto de entrada: configura o log e abre o menu
├── fileflow/
│   ├── __init__.py
│   ├── cli.py                 # Menu e interação com o usuário
│   ├── classifier.py          # Classificação por extensão (único ponto de decisão)
│   ├── config.py              # Categorias, extensões e constantes
│   ├── duplicate_detector.py  # Duplicados por SHA-256
│   ├── exceptions.py          # Exceções do projeto
│   ├── filesystem.py          # Verificações de links, reparse points e texto
│   ├── models.py              # Estruturas compartilhadas
│   ├── organizer.py           # Simulação, execução e movimentação segura
│   ├── reporter.py            # Relatórios, JSON e histórico
│   ├── scanner.py             # Listagem dos arquivos da pasta
│   └── validator.py           # Validação de segurança do caminho
├── tests/                     # Testes automatizados (unittest)
├── data/                      # Relatórios e histórico (ignorados pelo Git)
├── logs/                      # Logs locais (ignorados pelo Git)
├── README.md
├── requirements.txt
├── .gitignore
└── LICENSE
```

## Requisitos

- Python 3.11 ou superior.
- Windows 10/11 (plataforma principal). Os testes também passam em Linux.

## Instalação

```powershell
git clone https://github.com/<seu-usuario>/FileFlow.git
cd FileFlow
python --version
```

Não é necessário instalar pacotes. O `requirements.txt` existe apenas para deixar isso documentado.

## Como executar

```powershell
python main.py
```

```
========================================
               FILEFLOW
  ORGANIZADOR INTELIGENTE DE ARQUIVOS
========================================

1 - Organizar arquivos
2 - Simular organização
3 - Identificar arquivos duplicados
4 - Consultar categorias
5 - Consultar histórico de operações
0 - Sair
```

O caminho da pasta pode ser absoluto (`C:\Users\voce\Downloads`) ou relativo, e pode ser colado com aspas (como faz o "Copiar como caminho" do Windows).

## Modo de simulação

Escolha a opção **2**. O FileFlow mostra o que faria e não altera nada. No final, oferece exportar a simulação em JSON.

## Como autorizar a organização

Escolha a opção **1**. O FileFlow executa primeiro a mesma simulação, exibe a pasta que será modificada e pede:

```
Digite SIM para confirmar ou pressione Enter para cancelar:
```

Qualquer resposta diferente de `SIM` cancela a operação sem mover nada. Após a organização, um relatório JSON é salvo automaticamente em `data/reports/`.

## Exemplo de funcionamento

Saída real de uma execução sobre uma pasta de teste em que `Documentos/trabalho.pdf` já existia:

```
[INFO] Analisando diretório...
----------------------------------------
RELATÓRIO DE SIMULAÇÃO
----------------------------------------
[INFO] 10 arquivos encontrados.
[INFO] 8 categorias identificadas.

Operações planejadas:
  documento.zip  ->  Compactados/documento.zip
  imagem.png  ->  Imagens/imagem.png
  LEIAME  ->  Outros/LEIAME
  musica.mp3  ->  Músicas/musica.mp3
  planilha.xlsx  ->  Planilhas/planilha.xlsx
  programa.py  ->  Programas/programa.py
  trabalho.pdf  ->  Documentos/trabalho_1.pdf
  video.mp4  ->  Vídeos/video.mp4
  ...

Conflitos de nome (o arquivo será renomeado, nada será sobrescrito):
  trabalho.pdf  ->  trabalho_1.pdf

Arquivos ignorados:
  .desktop.ini (arquivo oculto ou de sistema)

[INFO] 9 arquivos seriam movimentados.
----------------------------------------
[SIMULAÇÃO] Nenhum arquivo foi movimentado até aqui.
[CONFIRMAÇÃO] A pasta abaixo será modificada:
  ...\Downloads
  9 arquivo(s) serão movidos para subpastas. Nada será excluído.
Digite SIM para confirmar ou pressione Enter para cancelar: SIM
...
[SUCESSO] Organização concluída.
```

## Categorias

| Categoria | Extensões |
|---|---|
| Documentos | .pdf .doc .docx .txt .odt .rtf |
| Imagens | .jpg .jpeg .png .gif .bmp .webp .svg .tiff |
| Vídeos | .mp4 .avi .mkv .mov .wmv .webm |
| Músicas | .mp3 .wav .flac .aac .ogg .m4a |
| Planilhas | .xlsx .xls .csv .ods |
| Apresentações | .ppt .pptx .odp |
| Programas | .py .java .js .html .css .cpp .c .php .sql .json .xml .yaml .yml |
| Compactados | .zip .rar .7z .tar .gz |
| Outros | extensões desconhecidas e arquivos sem extensão |

Para adicionar extensões ou categorias, edite apenas o dicionário `CATEGORIES` em `fileflow/config.py`. Uma extensão repetida em duas categorias gera erro na inicialização.

A classificação considera somente a extensão: ela não garante que o conteúdo do arquivo corresponda a ela, nem que o arquivo seja seguro. O FileFlow nunca abre, executa ou extrai arquivos.

## Como executar os testes

```powershell
python -m unittest discover -s tests -v
```

A suíte automatizada usa pastas temporárias (`tempfile`), sem tocar em arquivos pessoais. Ela cobre classificação, validação de caminhos, links simbólicos, hard links, revalidação de diretórios e arquivos, movimentação sem sobrescrita, cópia entre volumes, integridade SHA-256, interrupções e diário de recuperação, nomes não UTF-8, duplicados, relatórios, histórico e fluxo do menu. Um teste de permissões POSIX é pulado no Windows e quando executado como administrador/root. Execute `python -m pytest -q` ou `python -m unittest discover -s tests -v` para conferir o resultado no seu ambiente.

## Segurança: o que o FileFlow garante

- Nunca exclui arquivos do usuário e nunca sobrescreve um arquivo existente.
- Nunca executa, abre ou extrai arquivos; não usa `eval`, `exec` nem comandos de shell.
- Só move arquivos que estão diretamente dentro da pasta escolhida, para subpastas dela.
- Não percorre subpastas e não segue links simbólicos.
- Não faz conexões de rede.

## Limitações conhecidas

- **Compatibilidade de movimentação POSIX**: Linux usa `renameat2(RENAME_NOREPLACE)` com descritores de diretório. No macOS, tenta `renamex_np(RENAME_EXCL)` para o staging; se a primitiva segura não estiver disponível, a operação falha conservadoramente e preserva a origem. Outros sistemas POSIX precisam ser validados antes do uso.
- **Movimentação entre volumes**: quando a renomeação retorna erro de volume diferente, o FileFlow copia para um destino criado exclusivamente, compara SHA-256, sincroniza os dados e só então remove a origem por staging verificado. Se a cópia falhar antes da remoção, a origem é preservada.
- **Arquivos em uso**: no Windows, arquivos bloqueados por outro programa geram erro de permissão e são preservados. Não há detecção prévia de arquivos abertos em Linux/macOS, onde o sistema normalmente permite movê-los.
- **Revalidação de arquivos**: usa tamanho, data de modificação em nanossegundos, dispositivo, inode e quantidade de hard links. Não elimina todas as janelas de corrida possíveis em sistemas de arquivos que não oferecem operações atômicas equivalentes.
- **Interrupção com Ctrl+C**: o FileFlow tenta registrar o estado parcial, salva relatório/histórico quando possível, retorna código 130 e mantém `.fileflow_operation.jsonl` para conferência. Uma queda abrupta de energia/processo pode ocorrer entre duas gravações do diário; confira sempre origem e destino antes de repetir.
- Arquivos vazios não são considerados na detecção de duplicados.
- A lista de pastas protegidas cobre os casos mais comuns, mas não é exaustiva. Use sempre a simulação antes de confirmar.
- O histórico e os relatórios ficam em `data/`, usam nomes de pastas e caminhos relativos de arquivos para reduzir exposição de caminhos absolutos. Essa pasta é ignorada pelo Git.
- **Metadados entre volumes**: o fallback Linux preserva modo, horários e atributos estendidos disponíveis. A cópia Windows de fluxos alternativos NTFS (ADS) e ACLs precisa ser validada em Windows real; não há teste Windows neste ambiente.
- **Arquivos ainda abertos**: em Linux/macOS, um processo pode continuar escrevendo em um arquivo aberto após a movimentação. O FileFlow revalida o snapshot, mas não consegue detectar universalmente todos os handles abertos.

## Possíveis melhorias futuras

- Desfazer a última organização a partir do relatório JSON.
- Categorias personalizadas em um arquivo JSON externo.
- Modo recursivo opcional, com limite de profundidade.
- Argumentos de linha de comando (`--simular`, `--pasta`) para uso em scripts.
- Interface gráfica (por exemplo, Tkinter).
- Testes em CI (GitHub Actions) com Windows, Linux e macOS.
- Organização adicional por data (ano/mês).

## Licença

Distribuído sob a licença MIT. Consulte o arquivo [LICENSE](LICENSE).
