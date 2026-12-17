# Letras e Cores: site e sistema de gestão escolar

Site institucional da escola e sistema de gestão escolar (alunos, professores, turmas, notas,
frequência, atividades, ano letivo, rematrícula, ficha individual, histórico e documentos da secretaria).

## Tecnologias

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.12, Flask 3.1, Flask-JWT-Extended, bcrypt, Gunicorn |
| Banco | PostgreSQL (Supabase) em produção; SQLite só no desenvolvimento local |
| Frontend | HTML, CSS e JavaScript puro, servidos pelo próprio Flask |
| Hospedagem | Render (serviço web) + Supabase (banco) |

## Perfis de acesso

- **Administrador:** tudo, inclusive usuários administrativos, registro de atividades (auditoria) e cópia de segurança.
- **Secretaria:** cadastros, documentos e arquivo morto.
- **Coordenação:** parte pedagógica (notas, faltas, atividades, boletins e histórico).
- **Professor:** diário (chamada e notas) e agenda das turmas em que leciona.
- **Aluno:** atividades, frequência, notas, ficha e boletim.

Todos os perfis trocam a própria senha pelo botão **🔑 Senha** no topo da tela. Quem esqueceu a senha
usa **Esqueceu sua senha?** na tela de acesso e recebe um código de 6 dígitos por email ou SMS
(professores e equipe no email/celular do cadastro; alunos no email do aluno ou no celular do responsável).

## Rodar localmente

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                               # ajuste ADMIN_EMAIL e ADMIN_PASSWORD
python app.py                                      # http://localhost:5000
```

Sem `DATABASE_URL`, o sistema usa o arquivo `escola.db` (SQLite) na pasta do projeto. O primeiro
administrador é criado com `ADMIN_EMAIL` e `ADMIN_PASSWORD`.

## Testes

```bash
pip install pytest
python -m pytest -q                                          # SQLite
TEST_DATABASE_URL=postgresql://usuario:senha@localhost/teste python -m pytest -q tests/test_api.py   # PostgreSQL
```

O GitHub Actions roda a suíte nos dois bancos a cada push e pull request (`.github/workflows/testes.yml`).

## Produção

Veja [DEPLOY_SUPABASE_RENDER.md](DEPLOY_SUPABASE_RENDER.md). Em resumo:

- No Render o modo produção liga sozinho. O app **não inicia** sem `DATABASE_URL` (PostgreSQL),
  `SECRET_KEY` e `JWT_SECRET_KEY` (32+ caracteres) e `ADMIN_PASSWORD` (8+ caracteres). Isso evita
  rodar com banco em disco temporário (que perdia os dados) ou com chaves públicas.
- `GET /api/health` mostra se o app está de pé e qual banco está em uso (`"banco": "postgresql"`).
- Fotos de alunos ficam gravadas no banco (tabela `arquivos`) e só são exibidas para quem fez login
  e tem acesso ao aluno.

## Segurança

- Senhas com bcrypt; bloqueio temporário após 5 tentativas de login erradas.
- Token JWT com revogação no logout; perfis e acesso por turma conferidos no servidor.
- Consultas parametrizadas (sem SQL montado com dados do usuário).
- Textos vindos do banco são escapados antes de entrar no HTML (proteção contra XSS).
- Cabeçalhos: Content-Security-Policy, X-Frame-Options, X-Content-Type-Options, HSTS em produção.
- Registro de atividades (auditoria) de logins, cadastros, exclusões e alterações.

## Principais rotas da API

| Rota | Uso |
|---|---|
| `POST /api/login`, `POST /api/logout` | Entrar e sair |
| `POST /api/alterar-senha` | Trocar a própria senha |
| `POST /api/recuperar-senha/solicitar`, `POST /api/recuperar-senha/confirmar` | Esqueceu a senha: código por email ou SMS |
| `GET /api/health` | Situação do app e do banco |
| `GET /api/backup` | Cópia de segurança em JSON (administrador) |
| `GET /api/auditoria` | Registro de atividades (administrador) |
| `/api/alunos`, `/api/professores`, `/api/series`, `/api/disciplinas` | Cadastros |
| `/api/notas`, `/api/frequencia`, `/api/atividades` | Parte pedagógica |
| `/api/anos-letivos`, `/api/niveis`, `/api/rematriculas`, `/api/matriculas` | Estrutura acadêmica |
| `/api/alunos/<id>/ficha`, `/api/alunos/<id>/historico` | Ficha individual e histórico |
