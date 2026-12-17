# Publicação: Supabase (banco) + Render (site e sistema)

## Por que os dados sumiam

O plano gratuito do Render apaga o disco do serviço a cada reinício, deploy ou hibernação (depois de
15 minutos sem acesso). Quando o app rodava sem `DATABASE_URL`, ele gravava num SQLite nesse disco e,
na volta, criava um banco vazio. As fotos dos alunos também ficavam nesse disco.

Agora:

- no Render o app **se recusa a iniciar** sem `DATABASE_URL`, em vez de cair em silêncio no SQLite;
- as fotos são gravadas no banco;
- `GET /api/health` mostra qual banco está em uso.

## 1. Supabase

1. Abra o projeto no Supabase e clique em **Connect**.
2. Escolha **Transaction pooler** (porta **6543**) e copie a URL. Ela tem a forma
   `postgresql://postgres.SEU_PROJETO:SUA_SENHA@aws-0-sa-east-1.pooler.supabase.com:6543/postgres`.
3. **Não use** a "Direct connection" (`db.xxxxx.supabase.co:5432`): ela só funciona por IPv6 e o
   Render não tem saída IPv6. Esse era o erro "could not translate host name".
4. As tabelas são criadas sozinhas na primeira inicialização do app; não é preciso rodar SQL.

## 2. Render

No serviço web, em **Environment**, defina:

| Variável | Valor |
|---|---|
| `DATABASE_URL` | a URL do pooler (passo 1) |
| `SECRET_KEY` | texto aleatório com 32+ caracteres |
| `JWT_SECRET_KEY` | outro texto aleatório com 32+ caracteres |
| `ADMIN_EMAIL` | email do primeiro administrador |
| `ADMIN_PASSWORD` | senha forte com 8+ caracteres (só é usada para criar o primeiro administrador) |
| `PYTHON_VERSION` | `3.12.8` |
| `WEB_CONCURRENCY` | `2` (no plano gratuito, de 512 MB) |

Para gerar as chaves: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

### Recuperação de senha ("Esqueceu sua senha?")

Cada opção aparece ativa na tela de acesso só quando suas variáveis estão preenchidas.

| Variável | Valor |
|---|---|
| `SMTP_HOST`, `SMTP_PORTA` | servidor de email. Gmail: `smtp.gmail.com` e `587`. Email da HostGator: `mail.seudominio.com.br` e `465` |
| `SMTP_USUARIO`, `SMTP_SENHA` | a conta que envia. No Gmail, use uma *senha de app* (myaccount.google.com/apppasswords), não a senha normal |
| `SMTP_REMETENTE` | opcional, ex.: `Letras e Cores <escola@gmail.com>` |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_NUMERO` | SMS pela Twilio (serviço pago por mensagem) |

O celular de cada usuário da equipe é cadastrado em **🔐 Usuários** no painel; o dos professores, no
cadastro do professor; o dos alunos é o telefone do responsável.

### Não consigo entrar como administrador

`ADMIN_EMAIL` e `ADMIN_PASSWORD` só criam o administrador **na primeira vez** que o sistema sobe com um
banco vazio. Trocar essas variáveis depois não muda a senha gravada no banco. Para recuperar o acesso:

1. Em **Environment**, confira `ADMIN_EMAIL` e `ADMIN_PASSWORD` e acrescente `ADMIN_REDEFINIR_SENHA` = `sim`.
2. Salve (o Render reinicia o serviço). A conta `ADMIN_EMAIL` volta a ser administrador ativo com a senha
   `ADMIN_PASSWORD` (é criada se não existir) e os bloqueios por tentativas erradas são apagados.
3. Entre no sistema e **apague** `ADMIN_REDEFINIR_SENHA`; senão a senha volta a ser essa a cada reinício.

Em **Settings**:

- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn app:app --workers ${WEB_CONCURRENCY:-2} --threads 2 --timeout 120 --bind 0.0.0.0:$PORT`
- **Health Check Path:** `/api/health`

O arquivo `render.yaml` descreve a mesma configuração, caso prefira criar o serviço por Blueprint.

`FLASK_ENV=production` e `CORS_ORIGINS` não são mais necessários: o Render define `RENDER=true` e o app
liga o modo produção sozinho; as páginas e a API ficam no mesmo domínio.

## 3. Conferir

1. Depois do deploy, abra `https://SEU-SITE.onrender.com/api/health`. Deve aparecer
   `"banco": "postgresql"` e `"persistente": true`.
2. Se o deploy falhar, veja os **Logs**: a mensagem "Configuração insegura para produção" diz qual
   variável está faltando.
3. Entre como administrador, cadastre um aluno de teste, faça **Manual Deploy** (reinicia o serviço)
   e confira se o aluno continua lá.

## 4. Cópias de segurança

- No painel, aba **🔐 Usuários** → **Baixar cópia dos dados** (só administrador). Guarde o arquivo fora
  do servidor pelo menos uma vez por semana.
- O plano gratuito do Supabase não guarda backups que você possa restaurar. Para backups diários
  automáticos, use o plano Pro do Supabase ou rode periodicamente
  `pg_dump "$DATABASE_URL" > backup.sql` num computador da escola.
- Projetos gratuitos do Supabase são pausados após 7 dias sem uso; os dados ficam guardados, mas é
  preciso reativar o projeto no painel. O workflow `.github/workflows/manter-ativo.yml` evita isso
  (veja a seção 6).

## 5. Plano gratuito x pago

No plano gratuito do Render o serviço hiberna após 15 minutos sem acesso e leva cerca de 1 minuto
para acordar. Os dados **não** se perdem mais (estão no Supabase), mas o primeiro acesso fica lento.
O plano pago do Render elimina a hibernação.

## 6. Manter o site e o banco ativos (GitHub Actions)

O workflow `.github/workflows/manter-ativo.yml` chama `/api/health`, que lê a tabela `usuarios`
no Supabase:

- **a cada 10 minutos, de segunda a sábado, das 6h às 21h (horário de Brasília):** o Render não
  hiberna no horário em que a escola usa o sistema;
- **uma vez por dia, todos os dias:** o Supabase registra uso e não pausa o projeto.

Se o site ou o banco não responderem, a execução falha e o GitHub envia um e-mail ao dono do
repositório. Para testar na hora: aba **Actions → Manter site e banco ativos → Run workflow**.

O GitHub desativa workflows agendados de repositórios públicos após 60 dias sem commits. Para
evitar isso, o próprio workflow chama a API do GitHub a cada execução para se manter ativado. Se
mesmo assim ele aparecer como desativado na aba Actions, basta clicar em **Enable workflow**.

Para mudar o endereço do site, crie a variável `SITE_URL` em
**Settings → Secrets and variables → Actions → Variables**.

## Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| `could not translate host name "db.xxxxx.supabase.co"` | Use a URL do **Transaction pooler** (porta 6543) |
| `Configuração insegura para produção. Defina: ...` | Falta a variável indicada na mensagem |
| `password authentication failed` | Senha do banco errada na `DATABASE_URL` (caracteres especiais precisam de URL encoding) |
| `/api/health` mostra `"banco": "sqlite"` | `DATABASE_URL` não está definida no serviço |
