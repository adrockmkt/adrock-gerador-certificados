# Ad Rock Certificate Generator

Painel administrativo para cadastrar clientes e eventos, mapear campos em um PDF original, importar participantes de CSV e emitir certificados individuais ou em ZIP.

A interface segue a linguagem visual **Ad Rock Console UI** do projeto organizacional `relatorios-porvir`: fundo claro, cartões brancos, bordas azul claras, detalhes laranja e logo Ad Rock.

## Estado atual

O fluxo inclui login, clientes e eventos, templates e editor PDF, importação CSV, geração de certificados, modelos HTML e fila de e-mails (simulada por padrão). Há 115 testes automatizados, incluindo lote sintético de 500, restauração isolada e atualização com rollback. O estado de implantação e as pendências de homologação estão em [docs/release-validation.md](docs/release-validation.md). A instalação DigitalOcean fica em [mobiledelivery.com.br/gerador-certificados/](https://mobiledelivery.com.br/gerador-certificados/).

## Instalação local

Requer Python 3.9 ou superior e um navegador atual. No diretório do projeto:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m flask --app app init-admin
python -m flask --app app run
```

Guarde o `SECRET_KEY` da instalação fora do repositório e use o mesmo valor ao reiniciar. O `init-admin` solicita usuário e senha com pelo menos 12 caracteres. Para redefinir a senha localmente, use `python -m flask --app app reset-admin-password`; sessões anteriores são invalidadas.

O SQLite fica em `instance/certificates.sqlite3` e os arquivos privados em `instance/private` por padrão. Ambos são ignorados pelo Git. As variáveis disponíveis estão em [.env.example](.env.example).

### Evolução local de e-mails

O planejamento está em [docs/email-evolution.md](docs/email-evolution.md). A primeira
etapa acrescenta o mapeamento opcional da coluna `Email` no CSV, validação de
endereços e revisão de repetidos. Sem e-mail, a geração permanece disponível.
Na planilha modelo atual, acrescente a coluna `Email` antes de exportar para CSV.
Os modelos HTML por cliente já podem ser cadastrados, editados, excluídos e
conferidos em prévia com dados fictícios. No cadastro do cliente, abra **Modelos
de e-mail deste cliente**. Cole o HTML fornecido, informe o assunto e use
`{{nome}}`, `{{sobrenome}}`, `{{nome_completo}}`, `{{evento}}` ou `{{cliente}}`
nos textos. Salve depois de conferir. A prévia abre em outra aba sem salvar o
rascunho. O editor recusa conteúdo não suportado, preservando o modelo salvo.

Tabelas e estilos inline simples são aceitos; scripts, formulários, folhas de
estilo, CSS com funções/URLs e comentários condicionais precisam de adaptação.
Imagens e links devem usar HTTPS completo e não podem conter variáveis. As
imagens recebidas na pasta do ZIP serão publicadas pela equipe na implantação,
com os caminhos ajustados antes de colar o HTML; não há extração automática de ZIP.
Imagens ficam bloqueadas na prévia isolada para evitar rastreamento. A aparência
com as imagens e a compatibilidade nos leitores de e-mail dependem de homologação
com a arte final. Salvar ou visualizar um modelo não envia mensagens.

No detalhe do lote de certificados, abra **Preparar envio por e-mail ou consultar
fila**. Selecione o modelo e os certificados disponíveis (ou use **Selecionar
disponíveis**), confira a prévia da primeira mensagem e os assuntos/anexos de
cada pessoa, e confirme a fila. E-mails repetidos exigem confirmação adicional.
Revisões expiram em 30 minutos; alterações em destinatários, mensagens ou PDFs
exigem nova conferência. Mensagens com e-mail ausente ou PDF indisponível são
bloqueadas. Uma fila confirmada preserva destinatário, mensagem, nome de anexo e
hash do PDF; o worker confere esse hash antes de anexar.

É possível preparar grupos separados do mesmo lote; certificados já incluídos
não entram novamente, inclusive quando a confirmação é repetida ou simultânea.
O histórico é privado e permite cancelar pendentes. Cancelar não autoriza nova
inclusão automática; o reenvio controlado será tratado junto ao worker.
Por padrão, a fila é processada em modo simulado, sem conexão de e-mail. Exclusões são bloqueadas enquanto
houver mensagens pendentes, em processamento ou com resultado incerto; cancelar
os pendentes libera sua exclusão. Excluir cliente/evento/lote/certificado também
remove o histórico correspondente quando não há impedimentos.

### Processamento da fila

Execute no ambiente da instalação `python -m flask --app app process-email-queue
--limit 500`. O padrão `EMAIL_TRANSPORT=simulated` valida a mensagem MIME e seu
PDF, registra a tentativa como **Simulado (não enviado)** e não grava arquivos de
mensagem nem imprime destinatários. A simulação não é marcada como aceita nem é
convertida automaticamente em envio real. **Retomar esta mensagem** permite
colocá-la novamente na fila após conferência, mantendo o histórico anterior.

Para homologação controlada, acrescente `--dispatch-id ID` para processar somente
a fila selecionada, preservando pendentes de outras filas.

O ritmo padrão é 30 mensagens/minuto, configurável entre 1 e 120. O ritmo fica
persistido entre execuções. Um bloqueio de processo no mesmo diretório do SQLite
impede dois workers de enviarem simultaneamente; não remova o arquivo `.email-worker.lock`.
Use banco e disco locais, não NFS, e não misture instalações com o mesmo banco.
A execução termina quando não há pendentes elegíveis ou atinge o limite. Para
processamento contínuo, o serviço/timer deve invocar o comando periodicamente
(a configuração no servidor será feita apenas no deploy autorizado).

Os modelos de serviço/timer estão em `deploy/gerador-certificados-email.*`.
O timer só processa com SMTP explicitamente habilitado; antes de ativá-lo, confira
as filas existentes. Para atualizar código com timer ativo, pare primeiro timer
e serviço de e-mail. O backup pausa ambos, inclusive um worker oneshot executando.

Recusas temporárias permitem até três tentativas por ciclo, com esperas de 60 e
120 segundos; novas execuções retomam as elegíveis. Falhas definitivas exigem
ação manual. Um processo interrompido ou uma conexão perdida durante o envio
resulta em **Resultado incerto**, sem repetição automática: confira o identificador
no provedor e registre se a mensagem foi aceita ou comprovadamente não aceita.
Somente após confirmar não aceitação será possível autorizar nova tentativa.
O Message-ID auxilia a investigação, mas não garante deduplicação pelo provedor.

Antes de qualquer envio real, configure o remetente, autenticação do domínio,
cotas no provedor e variáveis SMTP de [.env.example](.env.example). São necessários
TLS (STARTTLS ou TLS direto), credenciais próprias, `EMAIL_TRANSPORT=smtp`,
`EMAIL_SEND_ENABLED=1` e a opção `--allow-real`. Nunca desative a validação de
certificado TLS. Não habilite sem autorização e homologação. O limite por minuto
deve respeitar a cota por segundo; a cota diária deve ser conferida no provedor.

`EMAIL_SMTP_AUTH_METHOD=auto` mantém a seleção normal do servidor. Para o Google
Workspace desta instalação, o método `login` negocia o desafio LOGIN sem resposta
inicial embutida. Ele só é usado se anunciado pelo servidor e sempre após TLS.
Não há consulta automática de cotas via SMTP. Os testes automatizados não fazem
envios reais; a homologação controlada na DigitalOcean está registrada em
[docs/release-validation.md](docs/release-validation.md).
Tentativas e ações administrativas ficam no histórico privado.
Remetente, Reply-To e Message-ID são registrados na primeira tentativa e mantidos
nas repetições automáticas; uma retomada manual inicia novo ciclo com a configuração
vigente. Dados sensíveis e respostas brutas do SMTP não são registrados em logs.

Para atualizar um banco SQLite existente, pare a aplicação e os processos de
trabalho, faça backup do banco e dos arquivos privados e execute no mesmo ambiente
da instalação: `python -m flask --app app upgrade-db`. Depois reinicie a aplicação.
O comando é repetível e preserva participantes antigos com e-mail vazio. Não há
alteração automática de colunas ao iniciar o servidor. A reversão recomendada é
voltar o código anterior (que ignora a coluna nova); restauração só com backup
validado e avaliação dos dados criados após a cópia. Instalações novas já incluem
a coluna e a tabela de modelos. A migração `002_email_templates` cria a tabela em
instalações existentes; iniciar o app não altera mais um esquema já existente.
A migração `003_email_dispatches` acrescenta filas e mensagens persistidas.
A migração `004_email_worker` acrescenta controle de tentativas, histórico de ações
e ritmo de processamento, preservando as mensagens já enfileiradas.
Aplique e valide primeiro em cópia privada do banco, nunca no original.

## Uso

1. Entre com a conta administrativa e cadastre o cliente e o evento.
2. Envie o PDF original diagramado, com uma página, sem senha e sem o nome do participante impresso. Associe o template ao evento. O arquivo original é preservado.
3. Abra o editor, escolha **Nome completo** e clique em **Adicionar campo**. Arraste o campo até a área reservada ao nome. Ajuste largura, altura, máximo de linhas, fonte, tamanho, cor e alinhamento; salve a configuração. O nome completo combina `Nome` e `Sobrenome` do CSV. Nomes longos podem ser reduzidos ou quebrados em duas linhas dentro da área definida.
4. Abra **Prévia PDF** no editor e confira o resultado real. Se necessário, ajuste e salve uma nova versão. A emissão usa a versão salva mais recente no momento em que o lote é criado.
5. No evento, abra **Participantes e importação CSV**. Baixe a planilha modelo (.xlsx), preencha as colunas `Nome` e `Sobrenome` e exporte a aba `Participantes` como CSV UTF-8. Envie o CSV (com ou sem BOM), separado por vírgula ou ponto e vírgula. Escolha as colunas de nome e sobrenome, revise linhas inválidas e duplicadas e confirme a importação.
   Após importar, a própria página mostra se falta associar um template, configurar o nome ou seguir para a geração.
6. Abra **Gerar certificados**, confirme que conferiu a prévia e gere o lote. Baixe os PDFs individuais ou o ZIP. O resultado registra separadamente os nomes que não couberam no campo.

O menu **Certificados** reúne eventos e lotes, com filtro por cliente, links para os PDFs individuais e download do ZIP. Os nomes dos PDFs baixados incluem o evento e o participante; nomes duplicados recebem IDs distintos. ZIPs de lotes antigos têm os nomes internos ajustados no download.

Na lista de templates, **Excluir** remove o PDF e suas configurações após confirmação; se houver lotes que usaram uma versão desse template, a exclusão é bloqueada até que esses lotes sejam removidos. Eventos associados ficam sem template, mas permanecem cadastrados. Na página de certificados, é possível excluir um evento, um lote inteiro ou um certificado individual. Excluir um certificado atualiza o ZIP do lote; se ele era o último registro, o lote também é removido. Excluir lote ou certificado preserva eventos e participantes.

Nas páginas de cliente e evento é possível alterar o nome ou abrir a confirmação de exclusão. Excluir um evento remove suas importações, participantes, lotes, certificados e arquivos CSV/PDF/ZIP gerados. Excluir um cliente faz isso para todos os seus eventos. Templates PDF permanecem no catálogo, pois podem ser reutilizados por outros eventos. Backups anteriores ainda podem conter os dados até sua expiração.

O limite atual é 5 MB por upload, 500 linhas de dados por CSV e 500 participantes por lote. Templates com rotação de página são recusados até que o editor suporte essa geometria. Estão disponíveis Helvetica Regular e as famílias abertas Montserrat, Lato e Poppins em Regular e Semibold. As licenças OFL ficam junto aos arquivos de fonte. O tamanho de fonte é reduzido até o mínimo configurado quando necessário.

Na página **Templates PDF**, o modelo do certificado em Illustrator (.ai) fica disponível para download como referência de design. O sistema usa o PDF enviado na emissão; o arquivo `.ai` não substitui essa etapa.

PDFs horizontais de proporção A4 exportados em tamanho muito pequeno ou grande são ajustados para A4 horizontal no arquivo de trabalho. O arquivo enviado permanece guardado e pode ser baixado pela lista de templates. A página não pode ter rotação definida. Para qualidade de impressão, prefira exportar o original diretamente em A4 com imagens em boa resolução.

## Segurança e operação

Todos os documentos e dados ficam atrás de login. Há proteção CSRF, hash de senha, limitação de tentativas de login, cookie de sessão protegido e cabeçalhos de segurança. PDFs e CSVs não são servidos por `static/`. O CSV original é removido após confirmação; participantes e certificados emitidos permanecem até exclusão administrativa conforme a política de retenção que ainda será definida.

As exclusões de arquivos e registros não formam uma transação única entre SQLite e o sistema de arquivos. Se a limpeza dos arquivos falhar depois da alteração no banco, podem restar arquivos privados órfãos que exigem verificação operacional. Backups anteriores também podem conservar cópias até sua expiração.

Para produção, configure `SESSION_COOKIE_SECURE=1`, HTTPS no proxy, `TRUSTED_HOSTS`, um `SECRET_KEY` persistente, permissões restritas em `instance/` ou no diretório privado e backups consistentes do banco e dos PDFs. Execute com um servidor WSGI, como Gunicorn, instalado com `pip install -e '.[production]'`. **Não use `flask run` em produção.** O app cria as tabelas iniciais automaticamente em uma instalação vazia; alterações futuras do esquema exigirão migrações versionadas. Antes do deploy, teste backup/restauração, desempenho com arquivos reais e a política de retenção. Veja [prontidão de produção](docs/production-readiness.md).

Na VPS atual, o código fica em `/home/adrock/apps/gerador-certificados`, os dados em `/var/lib/gerador-certificados` e o backup local em `/var/backups/gerador-certificados`. O NGINX encaminha somente o subcaminho do gerador ao Gunicorn em `127.0.0.1:8012`. A senha inicial do administrador foi gerada no servidor e guardada em `/root/gerador-certificados-bootstrap.txt`, com acesso exclusivo ao root. Após guardá-la em um gerenciador de senhas, remova esse arquivo. A cópia externa dos backups e a política de retenção dos certificados ainda precisam ser definidas.

Testes:

```bash
python -m unittest discover -s tests -v
```

Os documentos de governança da Ad Rock ficam no diretório organizacional `modelos_de_codigo`; são consultados e não são copiados para este projeto.
