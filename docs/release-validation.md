# Validação da evolução Ad Rock / DigitalOcean

## Ordem autorizada

Em 26/11/2026 o responsável autorizou: testes locais, atualização da instalação
DigitalOcean existente, validação no servidor e só depois preparação da AWS.
O envio real fica restrito a uma mensagem de homologação à própria caixa do
responsável após configurar a senha de aplicativo. Credenciais fora do Git/chat.

## Critérios

- Suíte completa local e na revisão exata em staging no servidor.
- Lote sintético de 500: importar, gerar PDFs reais, revisar, confirmar e montar
  cada MIME com o anexo da pessoa correta. Relógio simulado valida 998 segundos
  entre 500 reservas a 30/min; isso não é teste de entregabilidade.
- Backup antes da troca; parada coordenada de app/worker/timer; restauração em
  diretório isolado com integridade SQLite. Links/path traversal recusados.
- Git limpo antes da troca, commit fixo publicado, migração explícita, serviço
  saudável e rotas privadas validadas no domínio público.
- Manter modo simulado/SMTP desabilitado até autenticação e teste real.
- Documentar riscos e rollback, sem declarar garantia absoluta de funcionamento.

## Evidências iniciais locais

- Base de 106 testes passou antes da bateria adicional.
- Primeiro teste completo de 500 certificados/mensagens passou em 5,94 segundos
  nesta máquina, com 998 segundos de relógio simulado e zero envios reais.
- Novos testes de backup/restauração, parada/retomada de serviços (inclusive falha)
  e configuração oculta de SMTP implementados. Suíte final registrada abaixo.
- Suíte local final: 113 testes passaram, incluindo proteção do processamento
  por fila específica (`--dispatch-id`). Lote de 500: 6,12 segundos de execução
  nesta máquina, 998 segundos de relógio de envio simulado. Nenhum e-mail real.
- SSH confirmou versão anterior `ffcb724` em produção, árvore limpa, serviço
  ativo e 8,8 GB livres. SMTP Google porta 587 acessível sem autenticação/envio.

## Operação e recuperação

`deploy/update-vps.sh COMMIT` exige árvore limpa e worker/timer parados, faz
backup, aplica revisão já testada, migra e verifica o login. Em falha retorna ao
código anterior. As migrações são aditivas: rollback do código não exige remover
colunas/tabelas nem descartar dados criados após o backup.

O novo `deploy/backup-vps.sh` pausa timer, worker e painel nessa ordem e retoma
somente os que estavam ativos, em ordem reversa. `app/backup.py archive` exige
modo offline e bloqueia worker manual por lock. O backup permanece privado local
por 14 dias; cópia externa precisa de destino aprovado e continua pendente.

Para testar restore: `python app/backup.py verify BACKUP --target DIRETORIO_NOVO`.
Nunca restaurar sobre produção por esse comando. Uma restauração operacional
exige serviços parados, SMTP desabilitado e revisão de TODOS os pendentes do
backup: mensagens podem ter sido aceitas depois da cópia. Não retomar envios
automaticamente a partir de um backup antigo. Conferir com o provedor e cancelar
pendentes antigos antes de habilitar o processamento.

Configuração de senha Google: executar localmente
`python deploy/configure-google-smtp.py --account ENDERECO_PRINCIPAL`.
Senha lida sem eco e enviada por stdin ao SSH, com arquivo remoto 0600 e escrita
atômica. O comando mantém o envio real desabilitado e não altera a senha Google.

## Pendências de homologação

- Concluído: senha de aplicativo, autenticação real e PDF recebido na caixa de entrada.
- Gmail/Outlook com arte final, DNS/remetente e cotas aplicáveis.
- Cópia externa de backup e política de retenção de certificados.
- AWS ainda não será alterada nesta validação.

## Primeira tentativa de atualização

Os 113 testes passaram no staging da DigitalOcean em 319,66 segundos; o teste de
500 levou 55,29 segundos. Backup restaurado isoladamente com integridade ok e
22 entradas verificadas. A primeira troca aplicou as quatro migrações, mas a
checagem HTTP imediata falhou antes de o Gunicorn estar pronto e acionou rollback.
O rollback revelou permissões 0600 criadas pelo checkout sob umask 077. A versão
anterior foi recuperada e o login voltou a HTTP 200 após corrigir a leitura dos
arquivos. Nenhum dado foi restaurado sobre produção ou perdido.

Correção do roteiro: espera por HTTP 200, validação de inicialização como certgen
e reaplicação de permissões também no rollback. Novo teste executa ambos os
caminhos com falha inicial de conexão e checkout que recria arquivos restritos.

## Segunda implantação e diagnóstico SMTP

A revisão `76f83e0` foi instalada e o login público retornou 200. O teste
autenticado pelo HTTPS verificou privacidade, login, geração de PDF, download
individual/ZIP, modelos HTML, revisão, confirmação e cancelamento da fila. Dados
fictícios removidos. Novo backup restaurado isoladamente: integridade ok e 23
entradas verificadas; nenhum dado foi restaurado sobre produção.

A credencial Google já configurada autenticou pela máquina local. No servidor,
TLS/saudação funcionaram, mas a seleção automática de autenticação encerrou a
conexão antes de DATA. LOGIN com desafio (sem resposta inicial embutida), anunciado
pelo próprio Google, retornou código 235 no mesmo servidor. Ajuste configurável
`EMAIL_SMTP_AUTH_METHOD=login`, com teste de regressão antes da implementação.
Nenhuma senha ou endereço pessoal foi incluído neste repositório.

## Envio real homologado

A revisão `8ad1a84` passou nos 115 testes locais; no servidor foram repetidos os
16 testes do processador/SMTP e a inicialização como usuário do serviço. A única
mensagem de homologação foi aceita pelo Google e encontrada na caixa de entrada
do responsável (não em spam), pelo mesmo Message-ID. O PDF recebido foi aberto
pelo conector e seu texto conferido: certificado de teste, sem validade. O teste
anterior falhara antes de DATA; a retomada usou o mesmo registro, sem criar lote
duplicado. Dados fictícios e arquivos de homologação removidos do sistema.

As unidades `gerador-certificados-email.service/.timer` processam lotes em segundo
plano como certgen, respeitando o ritmo e os bloqueios já testados. ExecCondition
exige SMTP e envio habilitado; nenhuma senha fica nos argumentos ou no Git. Antes
de habilitar, confirmar que não há pendentes antigos sem revisão. Backup e
atualização também reconhecem worker oneshot em estado activating.

## Encerramento da validação DigitalOcean

- Revisão de código `0e5b964`: suíte completa na instalação passou com 115 testes
  em 304,595 segundos. Lote de 500 levou 46,81 segundos de execução, conferindo
  cada destinatário e o conteúdo do PDF anexo; 998 segundos de relógio simulado,
  zero e-mails reais nessa suíte. Os mesmos 115 testes já passaram localmente.
- Unidades systemd instaladas e verificadas. O journal confirmou que a condição
  impede processamento quando SMTP está desabilitado. Durante a parada coordenada,
  uma condição em execução recebeu TERM; a execução seguinte foi bloqueada
  normalmente. Nenhuma mensagem pendente ou em processamento no banco.
- Backup executado com timer de e-mails iniciado: painel e timer foram retomados.
  Restauração do arquivo mais recente em diretório novo: integridade ok, 23 entradas
  verificadas, arquivo privado 0600; cópia temporária removida após conferência.
- Login público `/gerador-certificados/login`: HTTPS 200; painel sem sessão: 302.
  Serviço web e timer diário de backup ativos. O timer de envio foi parado após
  a verificação e o ambiente permanece `simulated`/envio desabilitado.
- Revisão do diff operacional e documental: APROVAR. Sem nova dependência,
  credenciais/dados pessoais no Git ou alteração na AWS. A sincronização final
  acrescenta apenas documentação ao código testado, sem reiniciar os serviços.

Pendências: autorização para disparos gerais, destino de backup externo, canal de
alerta, retenção de certificados, arte final e teste Outlook. Um único recebimento
Gmail não comprova entregabilidade de um lote ou compatibilidade com outros leitores.
Continuidade registrada em [handoff](handoffs/HANDOFF-2026-11-26-01.md).
