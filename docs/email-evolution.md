# Evolução de envio de certificados

## Escopo autorizado em 26/11/2026

Base comum Ad Rock e Porvir no mesmo repositório, instalações independentes com
banco, arquivos, credenciais, remetente e backup próprios. Desenvolvimento local;
deploys em DigitalOcean e AWS dependem de autorização específica. Não enviar
mensagens reais durante o desenvolvimento. O PDF aprovado prevê 24 horas de
serviços (estimativa anterior da conversa: 32); controlar escopo, sem tratar horas
como critério de qualidade ou autorização para omitir verificações.

Um administrador opera clientes/eventos. Importação com e-mail opcional para
preservar emissão sem envio. E-mail vazio impede envio, mas não geração; endereço
preenchido inválido exige correção. Um certificado é ligado ao destinatário por
IDs, nunca pelo nome do arquivo. Nomes e endereços repetidos exigem revisão.

Modelo HTML por cliente com assunto, edição de código, variáveis permitidas
`nome`, `sobrenome`, `nome_completo`, `evento` e `cliente`. Não executar Jinja do
usuário. Valores pessoais escapados, HTML validado e prévia isolada. Imagens
HTTPS hospedadas no domínio da instalação; sem upload ZIP automático nesta etapa.
PDF privado anexado: sem links públicos de download.

Disparo confirmado pelo administrador cria snapshot de destinatário, mensagem e
certificado. Fila persistida no SQLite, processo CLI independente do HTTP, ritmo
configurável, adaptador simulado padrão e SMTP TLS configurado separadamente.
Retentativas limitadas para recusas temporárias; resultados incertos não são
reenviados automaticamente. Identificador único impede recriar o mesmo envio
por clique repetido. “Aceito” não significa entregue. Automação de devoluções,
aberturas e cliques fora do escopo; acompanhamento no provedor será operacional.

Backup consistente com banco e arquivos, cópia externa configurável, retenção e
teste de restauração. Provedor externo e canal de alerta aguardam definição.
Nunca versionar dados reais ou segredos.

## Arquitetura e decisões

- Manter Flask/SQLAlchemy e SQLite, sem Redis/Celery nesta escala.
- Migrações explícitas e versionadas; não modificar banco existente no startup.
- Primeiro upgrade aditivo: coluna nullable `participants.email`, preservando IDs.
- Worker usa reserva atômica; tarefas interrompidas após iniciar envio ficam em
  estado incerto até revisão, pois SMTP não garante entrega exatamente uma vez.
- Exclusões devem respeitar envios pendentes para evitar anexos removidos.
- Sem mudanças na autenticação ou acesso público aos documentos.

## Etapas sequenciais e critérios

1. **Destinatários e migração:** importar e revisar e-mail, sinalizar endereços
   repetidos, preservar importações sem e-mail. Testar banco legado, upgrade
   repetido, rejeição de cabeçalhos/injeção e escape de HTML na listagem.
2. **Modelos HTML:** CRUD por cliente, variáveis restritas, prévia isolada,
   validação de assunto/URLs/conteúdo ativo. Testar XSS, variáveis desconhecidas e
   acesso autenticado. Usar modelo demonstrativo, aguardando arte Porvir.
3. **Lote de envio:** prévia, confirmação, snapshot, anexo correto, duplicação e
   histórico. Testar dados de clientes/eventos diferentes, falha do PDF e CSRF.
4. **Worker e transporte:** limites, retentativas e estados incertos; simulação
   local e teste SMTP controlado sem serviço externo. Testar concorrência,
   reinício e associação de cada MIME ao participante correto.
5. **Backup e instalações:** comando backup/restore, retenção, configuração
   externa, runbook DigitalOcean/AWS. Testar restauração em pasta temporária.
6. **Homologação:** suíte completa, revisão de segurança e navegador, lote
   simulado de 500, documentação de uso, checkpoint e riscos. Envio real,
   domínio, custos, infraestrutura e homologação Porvir seguem pendentes.

Cada etapa exige testes, revisão do diff e checkpoint antes da próxima.

## Progresso

- Etapa 1 implementada: mapeamento opcional, validação conservadora de endereço
  ASCII, domínio normalizado, revisão de e-mails repetidos, persistência e listagem.
  Acentos são aceitos nos nomes; endereços internacionalizados exigem avaliação
  futura de compatibilidade com o transporte. Não há verificação de existência da caixa.
- Migração `001_participant_email` via `flask --app app upgrade-db`, repetível,
  testada em banco legado temporário. Nenhum banco real foi alterado.
- Modelo XLSX existente permanece compatível: adicionar coluna Email manualmente.
- Revisão: sem dados reais, dependências novas ou alterações de infraestrutura.
  Riscos residuais: configuração real do provedor, validação visual no navegador,
  backup externo e teste de envio real seguem pendentes nas respectivas etapas.
- Etapa 2 implementada: modelos por cliente (criação, edição, listagem e exclusão
  confirmada), HTML fornecido por colagem, variáveis simples restritas, validação
  por lista explícita de elementos/atributos/estilos e saída reconstruída.
  Assuntos recusam quebras de linha. Valores pessoais são escapados no HTML.
- Prévia com iframe sandbox sem scripts, formulários ou acesso à origem, CSP
  restritiva no documento interno e imagens bloqueadas. A política da página
  permite estilos inline somente na rota de prévia para o HTML renderizado.
  Fonte: https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/iframe
  e https://www.w3.org/TR/CSP/#security-inherit-csp (consultados em 26/11/2026).
- Compatibilidade intencionalmente limitada: folhas CSS, funções CSS (incluindo
  rgb/url), comentários condicionais MSO e elementos não permitidos exigem
  adaptação. Não é importador universal de templates. ZIP e imagens serão
  tratados manualmente pela equipe, sem alteração automática do servidor.
- Migração `002_email_templates`: criação explícita da tabela no upgrade; app
  só faz bootstrap em bancos vazios. Exclusão de cliente remove seus modelos.
- Etapa 3 implementada: seleção de certificados por cliente/evento, escolha do
  modelo, prévia isolada da primeira mensagem, assuntos/anexos individuais e
  confirmação assinada com validade de 30 minutos. A assinatura carrega somente
  IDs e digest; dados pessoais ficam no banco privado, não na URL.
- Mudanças posteriores à revisão em destinatário, HTML, assunto ou PDF exigem
  nova conferência. Snapshot de mensagem, nome do destinatário, nome do anexo,
  caminho privado e SHA-256 do PDF é registrado atomicamente na confirmação.
  Não há cópia adicional do PDF; o worker deve validar o hash antes de enviar.
- Confirmação serializada por `BEGIN IMMEDIATE` no SQLite e restrições únicas
  de revisão/certificado. Grupos separados do mesmo lote são aceitos, mas
  certificados já enfileirados não entram novamente. Cancelamento afeta apenas
  pendentes e não permite reenvio implícito. Reenvio explícito fica na etapa 4.
- Exclusões bloqueadas para mensagens pending/processing/uncertain. Históricos
  cancelados/terminais são removidos junto com os certificados nas exclusões
  existentes. Cancelar pendentes libera as respectivas exclusões.
- Migração `003_email_dispatches` cria filas e mensagens. Nenhuma configuração
  de provedor ou envio real nesta etapa. Modelo HTML e SMTP Porvir aguardam cliente.
- Etapa 4 implementada: comando `process-email-queue`, padrão simulado sem
  sockets/arquivos de mensagens, transporte SMTP TLS opcional (sem chamadas
  externas no desenvolvimento), texto simples + HTML + PDF individual em MIME.
  Texto/HTML usam quoted-printable para preservar acentos sem depender de
  SMTPUTF8/8BITMIME; anexos usam base64. Destinatários continuam ASCII.
- PDF efetivamente anexado é lido uma vez com limite de 15 MiB e seu SHA-256
  comparado ao snapshot. Falhas de leitura, troca de arquivo ou cabeçalhos
  inválidos impedem o envio. Mensagens grandes/limites do provedor precisam ser
  validados na homologação; a cota diária não é consultável pelo adaptador SMTP.
- Ritmo global persistido, padrão 30/min (1–120 configurável), limite de até 500
  por execução. Worker exclusivo por bloqueio de arquivo local com `flock`,
  mantido durante toda a execução. Bancos/discos de rede não são suportados.
- Tentativa reservada e persistida antes da rede; interrupção deixa registro
  processing. Ao obter exclusividade após reinício, o worker muda reservas
  abandonadas para uncertain, nunca para pending. Timeout/desconexão durante
  transmissão também exige revisão. QUIT falho após aceitação não provoca retry.
- Recusas 4xx conhecidas: até 3 tentativas por ciclo com 60/120 segundos de
  intervalo, sujeitas às próximas invocações do comando. Erros definitivos
  exigem ação manual; falha de autenticação/TLS interrompe a execução atual.
- Painel registra tentativas (transporte, remetente, identificador, horário,
  resultado) e ações administrativas. Cancelamento, retomada e resolução de
  resultado incerto são confirmados e auditados. Accepted não pode ser
  reenviado pelo botão de retomada; uncertain exige consulta prévia ao provedor.
- Remetente/Reply-To/Message-ID preservados durante retry automático; retomada
  manual usa configuração vigente e mantém o histórico anterior. Simulado não
  significa aceito e exige retomada explícita antes de SMTP real.
- Migração `004_email_worker` preserva snapshots existentes e cria tentativas,
  ações e ritmo global. Atualizações de banco somente por comando explícito.
- DigitalOcean atualizada em 26/11/2026 após autorização: bateria local/servidor,
  lote sintético de 500, backup offline e restauração isolada, conforme
  [release-validation.md](release-validation.md). Autenticação Google e uma
  mensagem real com PDF recebida na caixa de entrada foram homologadas.
  Disparos gerais permanecem desabilitados. Arte final, Outlook, cópia externa
  de backup e implantação AWS seguem pendentes.
- Verificação da etapa 3 em 26/11/2026: 91 testes passaram. Cobertura nova:
  snapshot, anexo por ID/hash, confirmações simultâneas, seleções sobrepostas,
  grupos restantes do mesmo lote, revisão expirada/adulterada, alteração de
  destinatário/template/PDF, repetidos, arquivo fora da pasta, CSRF/login,
  cancelamento de pendentes e bloqueio de exclusões. Migrações repetidas mantêm
  registros legados. `git diff --check` sem problemas. Review local: APROVAR.
- Navegador: seleção de disponíveis excluiu participante sem e-mail; prévia
  personalizada renderizou em sandbox; confirmação criou histórico com dois
  pendentes. Banco e PDFs fictícios temporários; servidor de demonstração encerrado.
  Sem deploy, envio real, credenciais de provedor ou alteração em dados reais.
- Riscos pendentes: worker deve validar hash e estados antes do SMTP; resultado
  incerto não deve ser reenviado automaticamente. Não há garantia de entrega
  exatamente uma vez pelo SMTP. Medição de 500 mensagens e validação Gmail/Outlook
  pertencem à homologação; backups e provedor seguem nas etapas 4/5.
- Verificação da etapa 4 em 26/11/2026: 106 testes passaram. Cobertura nova:
  bytes MIME com acentos/To/PDF corretos, bloqueio de PDF alterado, simulação
  distinta de aceitação, limite de tentativas, desconexão durante DATA, falha de
  QUIT após aceitação, TLS antes da autenticação, identificação preservada em
  retry automático, bloqueio de worker concorrente e ritmo persistido, interrupção
  real simulada por KeyboardInterrupt após reserva, resolução manual, retomada,
  limpeza de histórico e migração repetida de fila legada. Testes SMTP usam
  adaptadores de rede substituídos: nenhum servidor SMTP real foi conectado.
- Navegador: histórico mostrou duas mensagens simuladas, tentativa/remetente/ID
  corretos e retomada explícita devolveu somente a mensagem escolhida a pending.
  Servidor temporário encerrado. `git diff --check` sem problemas; review local:
  APROVAR. Nenhuma credencial real, dependência nova, deploy ou dado real alterado.
- Limites operacionais: Linux/macOS, SQLite/disco local, cotas do provedor e
  autenticação de domínio ainda precisam de validação no ambiente final. Não há
  promessa de chegada à caixa de entrada nem deduplicação garantida no SMTP.
  Fontes consultadas: https://docs.python.org/3/library/smtplib.html e
  https://docs.python.org/3/library/email.message.html .
- Verificação de 26/11/2026: suíte original com 63 testes passou antes da mudança;
  suíte final com 69 testes passou (`.venv/bin/python -m unittest discover -s tests -q`).
  Testes de migração e mapeamento falharam antes da implementação e passaram
  depois. `git diff --check` sem problemas. Review local: APROVAR a etapa 1.
  Navegador e servidores não foram acessados; funcionamento visual ainda não foi
  homologado. Commit local contém somente código, testes e documentação.
- Verificação da etapa 2: navegação cliente → modelos → editor → prévia conferida
  no navegador com banco temporário e dados fictícios. Tabelas, padding, cor e
  fonte inline preservados. Logo do painel e mensagem renderizados; formulário
  de edição permanece aberto e inalterado ao conferir prévia em outra aba.
  Sem dados reais ou mensagens enviadas. Gmail/Outlook e arte Porvir pendentes.
- Suíte final da etapa 2: 78 testes passaram em 26/11/2026, incluindo preservação
  do modelo salvo após erro, prévia sem salvar, associação ao cliente, exclusão
  do cliente, CSRF/login, conteúdo ativo, variáveis desconhecidas e migração
  repetida. `git diff --check` sem problemas. Revisão local: APROVAR, com os
  limites de compatibilidade acima. Nenhuma dependência adicionada. Serviço de
  demonstração temporário encerrado após a conferência.
