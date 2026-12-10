# Segurança do FileFlow

O FileFlow é um organizador local. A organização começa com uma simulação e exige a confirmação literal `SIM` antes de mover arquivos. Esta documentação descreve os controles implementados nesta revisão; ela não substitui testes no sistema operacional de destino.

## Controles implementados

- Validação de diretórios críticos, com aliases conhecidos de macOS e Fedora Silverblue tratados de forma específica.
- Rejeição de links simbólicos, junctions e reparse points desconhecidos; tags conhecidas de placeholders de nuvem do Windows são permitidas para evitar bloquear arquivos OneDrive sob demanda.
- A varredura não entra em subpastas e só aceita arquivos regulares; ignora hard links, arquivos ocultos e arquivos temporários.
- Revalidação de tamanho, mtime em nanossegundos, dispositivo, inode e número de links antes da movimentação.
- No Linux, a movimentação usa descritores de diretório e `renameat2(RENAME_NOREPLACE)` para ancorar origem/destino e evitar seguir symlinks trocados na janela entre validação e uso.
- No fallback de cópia Linux, origem e pasta de categoria são abertas por descritores; o destino é criado exclusivamente, o conteúdo é verificado por SHA-256, metadados estendidos disponíveis são copiados e a origem é renomeada para nome temporário aleatório, conferida por inode e só então removida.
- Nos demais sistemas, o fallback usa staging e verificação de identidade; se a plataforma não oferecer uma primitiva exclusiva segura, a operação falha de forma conservadora e preserva a origem.
- O diário `.fileflow_operation.jsonl` é criado antes da primeira movimentação, sincronizado a cada evento e mantido quando há falha/interrupção. A contabilidade registra arquivos movidos, falhos e não processados.
- Relatórios JSON são gravados em arquivo temporário e publicados sem sobrescrever; `ensure_ascii=True` evita falhas com nomes que contenham surrogates/bytes não UTF-8.
- Histórico limitado a 1.000 entradas e 5 MiB na leitura, com validação de formato, bloqueio entre processos e gravação atômica com `fsync`.
- Logs e arquivos de dados usam permissões restritas em POSIX; entradas exibidas e registradas são sanitizadas contra controles e injeção de linhas.
- A validação de pastas não cria arquivos temporários; simulações e detecção de duplicados não alteram a pasta analisada.
- Hashes de duplicados usam leitura em blocos, rejeitam entradas não regulares e usam `O_NONBLOCK` quando disponível para não travar em FIFOs.

## Resultado dos testes desta revisão

- `pytest -q`: **108 aprovados, 1 ignorado e 25 subtestes aprovados**.
- Os testes cobrem cópia entre volumes simulada, substituição concorrente da origem, interrupção durante a cópia, nomes não UTF-8, JSON profundo, FIFO, symlink seguido de `..`, diário de recuperação, permissões de relatórios e histórico e validação sem escrita.
- O teste ignorado depende de permissões POSIX e não pode ser exercitado como administrador/root.

## Limitações que ainda exigem validação

- **Windows 10/11 não foi executado neste ambiente.** Junctions, `st_reparse_tag`, placeholders OneDrive, locks `msvcrt`, renomeação nativa e cópia entre volumes precisam de testes em Windows real. A janela estrutural de troca de pasta no Windows não recebe o mesmo ancoramento por `dirfd` disponível no Linux.
- **macOS e outros POSIX não foram executados.** O caminho `renamex_np(RENAME_EXCL)` precisa de validação prática. Se a primitiva não estiver disponível, o programa deve falhar preservando a origem.
- **Fluxos alternativos NTFS (ADS), ACLs Windows e ownership** não foram comprovados em cópia entre volumes. No Linux, atributos estendidos acessíveis pelo processo são copiados; a propriedade do arquivo continua sujeita às permissões do usuário.
- **Arquivos abertos em Linux/macOS:** o sistema pode permitir mover um arquivo enquanto outro processo ainda o mantém aberto. O snapshot reduz a janela, mas não detecta universalmente todos os processos escritores.
- **Interrupção abrupta:** o diário é sincronizado a cada evento, mas uma queda pode ocorrer entre a operação atômica e o registro seguinte. O diário é um auxílio de recuperação, não uma garantia de transação integral nem um mecanismo automático de desfazer.
- O histórico não possui assinatura HMAC nem cadeia criptográfica contra adulteração deliberada por alguém com acesso à mesma conta. O lock evita perda de atualização entre instâncias cooperantes, não impede adulteração local.

## Política de segurança

Não execute o FileFlow como administrador/root para organizar pastas comuns. Faça a simulação e confira o diário/relatório antes de repetir uma operação interrompida. Não considere a aplicação aprovada para uso em produção até concluir a validação em Windows 10/11 e revisar os itens de limitação acima.
