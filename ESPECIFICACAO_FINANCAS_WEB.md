# Meu App de Finanças — Web e servidor local

Versão proposta 1.0 | 09/12/2026 | Repositório novo: `app-financas-web`

## 1. Objetivo e escopo
Criar uma aplicação web desktop-first, responsiva, de uso pessoal, que reproduza as funcionalidades P0 do Android existente e permita edição bidirecional dos dados pela rede doméstica. O servidor é a autoridade sobre o estado compartilhado; o Android continua sendo plenamente utilizável offline. O navegador precisa do servidor, mas não da internet. Sem SaaS, telemetria, CDN, Open Finance, integração direta com Drive ou acesso público nesta entrega. Backup é independente de sincronização.

Referência obrigatória: repositório `JonnConstantino/app-financas-android`, particularmente `ESPECIFICACAO_APP_FINANCAS_V2.md`, `ARCHITECTURE.md`, `README.md`, `REVIEW_REPORT.md`, entidades Room, `FinanceRepository`, engines Kotlin, codec de backup e testes. Fixar SHA do Android usado como referência. Não inferir campos ou regras apenas deste documento. Antes de implementar, produzir `ANDROID_PARITY.md` com inventário de entidades, tipos, enums, operações, invariantes, telas, fixtures e lacunas. Ler também `CONTRATO_SYNC_V1.md`, normativo. Se houver divergência, preservar regras financeiras revisadas e documentar a adaptação do contrato nos dois repositórios antes de integrar.

## 2. Arquitetura e stack
- React + TypeScript estrito + Vite, Tailwind/shadcn, Recharts, TanStack Query; dependências empacotadas localmente. FastAPI, Pydantic, SQLAlchemy 2, Alembic, PostgreSQL. Docker Compose, Caddy, Pytest, Vitest e Playwright. Fixar versões compatíveis e lockfiles.
- Separar domínio puro, serviços de aplicação, persistência, API e interface. Nenhuma lógica financeira autoritativa em componentes React. DTOs separados de modelos de banco. Frontend consome API de negócio e consultas; sync utiliza os mesmos serviços e transações. Não criar dois caminhos de mutação incompatíveis.
- Estrutura sugerida: `backend/app/{domain,application,infrastructure,api}`, `backend/alembic`, `frontend/src/{features,components,api}`, `contracts/`, `tests/`, `infra/`, `docs/`. OpenAPI e fixtures de contrato versionados.
- Um usuário/proprietário inicial, vários dispositivos autorizados; sem multi-tenant comercial. IDs estáveis independentes do dispositivo. Servidor armazena dados normalizados, revisões, operações idempotentes, journal e conflitos conforme contrato.

## 3. UX e identidade visual
Interface em pt-BR, moeda BRL, fuso financeiro configurável (padrão America/Sao_Paulo), datas DD/MM/AAAA. Sidebar fixa recolhível, header com competência, intervalo, modo de relatório, ocultar valores e status da conexão. Dashboard com cartões de indicadores, evolução, distribuição, obrigações e atalhos. Tema claro/escuro, estados vazios úteis, skeletons, erros acionáveis, confirmação de ações irreversíveis, navegação por teclado, foco visível, contraste e gráficos acessíveis com alternativa tabular. Não usar dados fictícios em produção. Layout desktop aproveita largura para tabela e painel de detalhes; adaptação a tablet e celular. Sem copiar literalmente as telas mobile: manter identidade e semântica, otimizar para mouse/teclado.

## 4. Módulos e critérios funcionais
| Módulo | Entrega |
|---|---|
| Início | Saldo por conta e consolidado, saldo livre/reservado, receitas, despesas brutas, estornos, líquido, obrigações, evolução, modos Orçamento/Caixa/Compras e filtros iguais aos do Android |
| Contas | Cadastro, saldo inicial com data, edição, conciliação auditável, arquivamento condicionado, histórico e transferências atômicas |
| Lançamentos | Receitas/despesas, edição/exclusão conforme vínculos, busca, filtros, ordenação, detalhe livre e promoção a categoria |
| Categorias | CRUD, unicidade case-insensitive, arquivamento/reassociação explícita, gráficos com bruto/estornos/líquido |
| Cartões | Cadastro, ciclos, vencimentos, compra à vista/parcelada/preexistente, faturas, pagamentos parciais/totais, alocação reversível, estornos dentro dos limites V1 |
| Empréstimos | Novos/preexistentes, cronograma, parcelas futuras editáveis, pagamento parcial/total, quitação antecipada com desconto |
| Calendário | Heatmap mensal, modos de relatório, vencimentos, painel diário, navegação por competência |
| Planejamento | Recorrências e confirmação única, orçamento mensal e repetição, alertas 80%/100%, projeções 1/3/6/12 meses, cenário opcional e mínimo intramês |
| Metas/caixinhas | Reservas virtuais, aportes/resgates, histórico, saldo livre e realocação consistente |
| Exportação/backup | XLSX/CSV com paridade de dados e segurança contra fórmulas; backup completo versionado e criptografado, prévia/validação, restauração atômica protegida |
| Configurações | Perfil local, senha, dispositivos pareados, revogação, última sincronização por dispositivo, conflitos, versão, backup, preferências |

Todos os registros editáveis no Android devem possuir operação equivalente na web, respeitando as mesmas restrições. Dados derivados não têm CRUD genérico. Notificações locais Android e biometria são específicas do dispositivo; web apresenta lembretes na interface, sem obrigatoriedade de push. Preferências cosméticas ficam locais; regras financeiras compartilhadas somente se inventariadas.

## 5. Paridade financeira
- Persistir centavos inteiros, validar limites MAX_CENTS do Android e evitar overflow inclusive em somas. JSON de valores monetários como strings decimais inteiras; Python int validado, PostgreSQL BIGINT, TypeScript BigInt ou biblioteca decimal para cálculos exatos. Nunca usar float para dinheiro; conversão numérica em gráficos apenas para apresentação.
- Datas financeiras ISO YYYY-MM-DD, competências YYYY-MM, timestamps técnicos UTC. Mesma âncora de dias 29–31, distribuição de centavos, ordem determinística de alocação e datas de referência.
- Saldo inicial não é receita; transferência não altera consolidado; empréstimo recebido não é receita; desconto de quitação não é receita. Não contar compra e pagamento de fatura duas vezes. Estornos podem produzir despesa líquida negativa; não truncar valores negativos. Respeitar limitações V1 para estornos pós-quitação.
- Respeitar datas de abertura e reservas históricas; projeção inclui eventos futuros exatamente uma vez, pagamentos remanescentes, recorrências sem duplicação e mínimo intramês. Confirmar recorrência uma única vez mesmo com concorrência. Orçamento e recorrências não duplicam previsão.
- Portar os engines `AccountBalanceEngine`, `CreditCardEngine`, `FinancialReportEngine`, `PlanningEngine` e regras de `FinanceRepository` para Python, preservando semântica e testes. Não manter fórmulas divergentes no frontend. Gerar fixtures de entrada/saída a partir de testes Kotlin e executar em ambos os projetos. Comparar valores exatos, IDs lógicos, datas, totais e vínculos; investigar cada diferença. Usar no mínimo todos os cenários financeiros do REVIEW_REPORT.md.

## 6. API e persistência
`/api/v1` com endpoints de sessão, dispositivos, CRUD/commands por domínio e consultas (dashboard, relatórios, calendário, planejamento). Ações complexas: transferência, pagar fatura/empréstimo, estornar, confirmar recorrência, conciliar, arquivar, reservar; validar e gravar em transação única. Consultas paginadas e filtráveis. Mutação web envia idempotency key e revisão esperada; retorna conflito se estado ficou obsoleto, sem sobrescrever. Após commit atualizar caches React; consulta periódica moderada ou SSE autenticado opcional quando interface aberta; refresh ao focar. Mostrar falha sem fingir sucesso e preservar formulário. Não gravar automaticamente quando servidor indisponível; web offline fora de escopo.

Implementar endpoints de sincronização exatamente conforme contrato comum. Toda mutação de negócio, inclusive web/importação, gera alterações no journal na mesma transação. Proteger invariantes também no banco: FKs, unicidades, constraints e isolamento/locks. Serializar commits de sincronização para ordenação global segura do cursor. Evitar cascade destrutivo que perca tombstones.

## 7. Segurança e infraestrutura doméstica
- Configurar IP fixo ou reserva DHCP no roteador. DNS doméstico (roteador/Pi-hole/AdGuard, conforme ambiente) resolve `financas.home.arpa` para IP privado. Exemplo apenas; URL configurável. Garantir resolução no celular, inclusive considerando DNS privado; não alterar automaticamente DNS do aparelho. Não usar `.local` como DNS unicast convencional.
- Caddy serve frontend estático e proxy `/api` no mesmo origin; HTTPS com CA interna confiável. Documentar instalação da CA pública no navegador/PC e confiança explícita no Android conforme spec. Chave privada CA permanece protegida no servidor; nunca desabilitar validação TLS. Alternativa: domínio próprio com certificado válido obtido por DNS, sem publicar serviço, opcional.
- Compose: caddy, api, postgres; healthchecks, volumes persistentes para banco e dados Caddy; DB e API sem portas públicas, apenas proxy ligado ao IP LAN definido. Firewall permite LAN confiável, proíbe WAN, rede de convidados e IPv6 externo; sem port forwarding, UPnP ou túnel público. Não confiar apenas no DNS. Testar de fora da LAN. Wi-Fi de convidados/VLAN podem impedir acesso legítimo; documentar.
- Login obrigatório, senha inicial criada via comando administrativo seguro, Argon2id, cookies HttpOnly Secure SameSite, proteção CSRF/origin, rate limit, sessão com expiração. Pareamento com código aleatório de uso único, curto prazo, gerado na web autenticada; tokens fortes por dispositivo, hash no servidor, revogáveis, escopo mínimo. Não registrar tokens, senhas ou payload financeiro em logs. Política CSP, validação de entradas, nenhuma credencial no git. Segredos via arquivos/variáveis protegidas. Backup e disco/host protegidos; não alegar criptografia do PostgreSQL por padrão.
- `.env.example`, `docker-compose.yml`, `Caddyfile`, script de backup/restore, README com instalação Linux, DNS, TLS, firewall, upgrade, rollback, troubleshooting. Comandos esperados: `docker compose up -d --build`, migrations em etapa controlada, healthcheck local. Não executar no roteador real sem autorização.

## 8. Backup, migração e recuperação
Backup PostgreSQL consistente, criptografado, cópia fora do host, retenção configurável (sugestão 7 diários/4 semanais), teste de restauração. Exportação portável compatível com Android após verificar formato real do codec, ou deixar explicitamente incompatível até teste. Não chamar XLSX de backup completo. Drive segue como destino independente, manual inicialmente; API Drive futura não necessária para sync LAN. Restauração de dados compartilhados exige novo dataset/epoch, bloqueio de sync e reconciliação explícita de dispositivos, sem propagar deleções automaticamente. Documentar cópia antes de atualização, restore e recuperação de disco. Não sobrescrever dados reais no desenvolvimento.

## 9. Entregas e validação
1. Inventário Android e fixtures; contrato/OpenAPI; modelo e migrations; autenticação e infraestrutura.
2. Domínio e serviços com testes de paridade; API; journal e sync; importação inicial.
3. Todas as telas e operações da tabela; acessibilidade, responsividade e testes E2E.
4. Integração real Android, dois dispositivos, interrupção de rede, conflito, idempotência, restauração e backup. Testes de autenticação/revogação, TLS, integridade, limite de payload, concorrência e cursor. Simular servidor parado e reiniciado. Validar que navegador fora da LAN não conecta.
5. Entregar `README.md`, `ANDROID_PARITY.md`, `IMPLEMENTATION_STATUS.md`, `WEB_REVIEW_REPORT.md`, OpenAPI, fixtures, instruções de deploy e evidências de comandos/testes. Identificar testes não executados. Critério de pronto: CRUD equivalente, paridade de cálculo comprovada, sem perda/duplicação, todos os testes aplicáveis aprovados, implantação reproduzível em host limpo. Não declarar integração física validada sem execução real.
