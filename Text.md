# Plataforma AdN — Arquitetura (C4 Nível 2) — BFFs por Domínio (MVP 6 meses)

> **Stack:** React (Web/PWA) + NestJS (BFFs por domínio) · OPA · PostgreSQL (ODS) · Kafka/RabbitMQ · S3/MinIO · Keycloak

---

## Legenda
- **[Now]** entra no MVP (6 meses / 8 devs)  
- **[Later]** pós-MVP  
- **Ports IN** = como o BFF recebe (REST, eventos, cron)  
- **Ports OUT** = repositórios, bus de eventos e sistemas externos  
- **Adapters** = implementações concretas das Ports OUT

---

## C4 — Nível 2 (Contêineres) — Mermaid (BFFs por Domínio)
> Cole este bloco no draw.io → *Arrange → Insert → Mermaid* (autolayout horizontal).

```mermaid
%%{init: {'theme':'neutral','flowchart': {'htmlLabels': true}}}%%
graph LR

  %% ===== Estilos =====
  classDef now fill:#0b6e4f,color:#ffffff,stroke:#074d37;
  classDef later fill:#64748b,color:#ffffff,stroke:#44505f,stroke-dasharray:6 3;
  classDef infra fill:#374151,color:#ffffff,stroke:#262d38;
  classDef ext fill:#6b7280,color:#ffffff,stroke:#4a4f59;
  classDef ext2 fill:#1168bd,color:#ffffff,stroke:#0b4884;
  classDef adapter fill:#0b3c6d,color:#ffffff,stroke:#082640,stroke-dasharray:6 3;
  classDef security fill:#7c2d12,color:#ffffff,stroke:#561f0c;

  %% ===== UI & Edge =====
  UI["UI Única<br/><span style='font-size:70%'>React (Web/PWA)</span>"]; class UI now
  EDGE["Edge Router<br/><span style='font-size:70%'>Ingress/WAF/TLS</span>"]; class EDGE now

  %% ===== BFFs por domínio (cada BC = 1 BFF NestJS) =====
  subgraph BFFs["BFFs por Domínio (NestJS) — Ports IN: REST/Events/Cron — Ports OUT: Repo/Adapters/EventBus/OPA"]
    BFF_PORTF["BFF Portfolio & Planificación [BuildNow]<br/><span style='font-size:70%'>IN: REST, Events, Cron<br/>OUT: ODS, EventBus, FIC, FLASH(TOPAZ), OPA</span>"]; class BFF_PORTF now
    BFF_VIS["BFF Visits (Agenda & Visitas) [BuildNow]<br/><span style='font-size:70%'>IN: REST, Events, Cron<br/>OUT: ODS, Evidence(S3), Maps, WhatsApp, OPA, EventBus</span>"]; class BFF_VIS now
    BFF_COLL["BFF Collections (Cobrança) [BuildNow]<br/><span style='font-size:70%'>IN: REST, Events<br/>OUT: ODS, CRM-Facade, TOPAZ, EventBus</span>"]; class BFF_COLL now
    BFF_CRED["BFF CreditEval (Riesgo+Simulación) [BuildNow]<br/><span style='font-size:70%'>IN: REST, Events<br/>OUT: Sentinel, FIC, FLASH(TOPAZ), OPA, EventBus</span>"]; class BFF_CRED now
    BFF_DOC["BFF Docs [BuildNow]<br/><span style='font-size:70%'>IN: REST<br/>OUT: Evidence(S3), OnBase, OPA</span>"]; class BFF_DOC now
    BFF_NOT["BFF Notify [BuildNow]<br/><span style='font-size:70%'>IN: REST, Events<br/>OUT: WhatsApp, EventBus</span>"]; class BFF_NOT now
    BFF_RTE["BFF Routing [BuildNow]<br/><span style='font-size:70%'>IN: REST<br/>OUT: Google Maps</span>"]; class BFF_RTE now
    BFF_CAMP["BFF Campaigns [BuildLater]<br/><span style='font-size:70%'>IN: REST<br/>OUT: CRM-Facade</span>"]; class BFF_CAMP later
  end

  %% ===== Integração, Dados e Strangler =====
  subgraph INTEG["Integration & Data"]
    ODS["ODS Operacional — PostgreSQL [BuildNow]"]; class ODS infra
    OBJ["Evidence Store — S3/MinIO [BuildNow]"]; class OBJ infra
    BUS["Event Bus — Kafka/RabbitMQ [BuildNow]"]; class BUS infra
    SYNC["Sync TOPAZ (Assíncrono) — NestJS [BuildNow]"]; class SYNC infra
    CACHE["Cache — Redis [BuildLater]"]; class CACHE later
    OBS["Observability — Prom/Graf/Loki/Tempo [BuildNow]"]; class OBS infra

    subgraph CRMF["CRM-Facade (Strangler de SIGE)"]
      ACL["ACL Mapper (Anti-Corruption)"]; class ACL adapter
      ADP_SIGE["SIGE Adapter [BuildNow]"]; class ADP_SIGE adapter
      ADP_CRM["CRM Adapter [BuildLater]"]; class ADP_CRM later
    end

    OPA["Policy Engine (OPA) [BuildNow]"]; class OPA security

    ADP_TOPAZ["TOPAZ Adapter"]; class ADP_TOPAZ adapter
    ADP_RISK["Risk Adapter (FIC+Sentinel)"]; class ADP_RISK adapter
    ADP_ONB["OnBase Adapter"]; class ADP_ONB adapter
    ADP_WAPP["WhatsApp Adapter"]; class ADP_WAPP adapter
    ADP_MAPS["Maps Adapter"]; class ADP_MAPS adapter
  end

  %% ===== Sistemas externos =====
  SIGE["SIGE"]; class SIGE ext
  TOPAZ["TOPAZ (Core + FLASH)"]; class TOPAZ ext
  FIC["FIC"]; class FIC ext
  SENT["Sentinel"]; class SENT ext2
  ONB["OnBase (DMS)"]; class ONB ext
  WAPP["WhatsApp API"]; class WAPP ext2
  MAPS["Google Maps"]; class MAPS ext2
  CRM["CRM (futuro)"]; class CRM later

  %% ===== Fluxo UI -> BFFs =====
  UI --> EDGE
  EDGE --> BFF_PORTF
  EDGE --> BFF_VIS
  EDGE --> BFF_COLL
  EDGE --> BFF_CRED
  EDGE --> BFF_DOC
  EDGE --> BFF_NOT
  EDGE --> BFF_RTE
  EDGE --> BFF_CAMP

  %% ===== BFFs -> Dados/Adapters =====
  BFF_PORTF --> ODS
  BFF_VIS   --> ODS
  BFF_COLL  --> ODS
  BFF_CAMP  --> ODS

  BFF_DOC --> OBJ
  BFF_DOC --> ADP_ONB
  ADP_ONB  --> ONB

  BFF_CRED --> ADP_RISK
  ADP_RISK --> FIC
  ADP_RISK --> SENT
  BFF_CRED --> ADP_TOPAZ
  ADP_TOPAZ --> TOPAZ
  BFF_CRED --> OPA

  BFF_NOT --> ADP_WAPP
  ADP_WAPP --> WAPP

  BFF_VIS --> ADP_MAPS
  ADP_MAPS --> MAPS

  %% Collections / Campaigns via CRM-Facade (estrangulando SIGE)
  BFF_COLL --> CRMF
  BFF_CAMP --> CRMF
  BFF_PORTF --> CRMF
  CRMF --> ACL
  ACL  --> ADP_SIGE
  ADP_SIGE --> SIGE
  ACL -.-> ADP_CRM
  ADP_CRM -.-> CRM

  %% Eventos & Sync
  BFF_PORTF --> BUS
  BFF_VIS   --> BUS
  BFF_COLL  --> BUS
  BFF_CRED  --> BUS
  BUS --> SYNC
  SYNC --> TOPAZ

  %% Observabilidade / Cache
  OBS --- EDGE
  OBS --- BFF_PORTF
  OBS --- BFF_VIS
  OBS --- BFF_COLL
  OBS --- BFF_CRED
  CACHE --- ODS
```

---

## BFFs por domínio (DDD + Hexagonal)

| BFF (Domínio) | Propósito | **Ports IN** | **Ports OUT** | **Adapters** | Fase |
|---|---|---|---|---|---|
| **BFF Portfolio & Planificación** | Priorizar carteira/leads, gerar agenda e **tácticos** (bundle offline) | REST `/portfolio/*`, `/planning/*`; Events in (ex.: `customer.updated`); Cron semanal | **ODS** (repo), **EventBus** (`portfolio.prioritized`, `tacticos.generated`), **FIC**, **TOPAZ/FLASH** (condições do dia, somente leitura), **OPA** (políticas) | `TypeORMPortfolioRepository`, `KafkaEventBus`, `FICHttpClient`, `TopazHttpClient(FLASH)`, `OpaClient` | **[Now]** |
| **BFF Visits (Agenda & Visitas)** | Planejar/operar visitas, check-in/out, evidências, rota | REST `/visits/*`; Events in (lembretes); Cron (follow-ups) | **ODS** (repo), **S3/MinIO** (evidências), **Maps**, **WhatsApp**, **OPA**, **EventBus** (`visit.started|ended`, `evidence.attached`), **Auth** (claims) | `TypeORMVisitRepository`, `S3Client`, `GoogleMapsClient`, `WhatsAppClient`, `KafkaEventBus`, `OpaClient`, `KeycloakClient` | **[Now]** |
| **BFF Collections (Cobrança temprana)** | Ações de mora; cartas/contatos | REST `/collections/*`; Events in (`visit.ended`) | **ODS** (repo), **CRM-Facade** (estrangula SIGE), **TOPAZ** (contratos/status), **EventBus** (`collections.actioned`) | `TypeORMCollectionsRepository`, `SigeHttpClient` (via **CRM-Facade/ACL**), `TopazHttpClient`, `KafkaEventBus` | **[Now]** |
| **BFF CreditEval (Riesgo + Simulación)** | Consultar risco e **condições do dia** p/ simulação (**sem scoring**) | REST `/credit-eval/*`; Events in | **Sentinel**, **FIC**, **TOPAZ/FLASH** (condições), **OPA**, **EventBus** | `SentinelHttpClient`, `FICHttpClient`, `TopazHttpClient(FLASH)`, `OpaClient`, `KafkaEventBus` | **[Now]** |
| **BFF Docs** | Upload/OCR; custódia formal | REST `/docs/*` | **S3/MinIO** (evidências), **OnBase (DMS)**, **OPA** | `S3Client`, `OnBaseHttpClient`, `OpaClient` | **[Now]** |
| **BFF Notify** | Mensageria transacional | REST `/notify/*`; Events in (disparos) | **WhatsApp**, **EventBus** | `WhatsAppHttpClient`, `KafkaEventBus` | **[Now]** |
| **BFF Routing** | Geocodificação/ETA/rotas | REST `/routing/*` | **Google Maps** | `GoogleMapsClient` | **[Now]** |
| **BFF Campaigns** | Campanhas (consumo seletivo via SIGE no início) | REST `/campaigns/*` | **CRM-Facade** | `SigeHttpClient` (via **CRM-Facade/ACL**) | **[Later]** |

---

## Plataforma / Integração / Strangler

| Componente | Propósito | **Ports IN** | **Ports OUT** | **Adapters** | Fase |
|---|---|---|---|---|---|
| **UI Única (React Web/PWA)** | Front único para todos os BFFs | HTTP(S) via Ingress/WAF | — | — | **[Now]** |
| **Edge Router / Ingress** | TLS, WAF, roteamento p/ BFFs | HTTP(S) | Observabilidade | Exporters (Prom/Graf/Loki), mTLS | **[Now]** |
| **Auth (Keycloak)** | OIDC/OAuth2, PKCE, RBAC | OIDC flows | — | — | **[Now]** |
| **Event Bus (Kafka/RabbitMQ)** | Integração assíncrona | Producers/Consumers dos BFFs | **Sync TOPAZ**, DLQ/Replay | Connectors; (opcional) Schema Registry | **[Now]** |
| **Sync TOPAZ** | Sincronização ODS ↔ TOPAZ | Events in (bus) | **TOPAZ** APIs; relatórios de reconciliação | `TopazConnector` | **[Now]** |
| **ODS (PostgreSQL)** | Modelo operacional (write model) | Repos dos BFFs | CDC/Leituras | `TypeORM` | **[Now]** |
| **Evidence Store (S3/MinIO)** | Evidências (fotos/PDF/áudio) | Pre-signed URLs | — | `S3Client` | **[Now]** |
| **Observability** | Logs, métricas, traces | Exporters dos BFFs | Dashboards/Alertas | Prometheus/Grafana/Loki/Tempo | **[Now]** |
| **Cache (Redis)** | Cache de leitura & tokens | BFFs | — | `RedisClient` | **[Later]** |
| **CRM-Facade** (Strangler) | API interna “tipo CRM” p/ Leads/Accounts/Activities/Campaigns | REST interno `/crm/*` | **SIGE** (hoje) / **CRM** (futuro), **EventBus** | `SigeAdapter` + **ACL (Anti-Corruption)**; `CrmAdapter` (futuro) | **[Now]/[Later]** |

---

## Notas rápidas
- **BFFs separados por domínio**: cada BC expõe seu **próprio BFF NestJS** (Ports IN: Controllers REST, Subscribers de eventos, Schedulers/Cron).  
- **Hexagonal/DDD**: Domínio isolado; **Ports OUT** para Repositórios (ODS), Event Bus, OPA e sistemas externos via **Adapters**.  
- **Strangler (CRM-Facade)**: hoje mapeia **AdN ⇄ SIGE** com **ACL**; amanhã troca por `CrmAdapter` sem tocar no domínio.  
- **OPA**: políticas de autorização/mascaramento/gates de processo (**não** calcula score).  
- **FLASH/TOPAZ**: fonte única de **condições do dia** (somente leitura) para **CreditEval** e **Portfolio**.  
- **Event-driven**: eventos de domínio (`portfolio.prioritized`, `visit.started|ended`, `collections.actioned`, `tacticos.generated`); **DLQ/Replay** para resiliência.  
- **Dados**: **ODS** como write model operacional; **Sync TOPAZ** assíncrono com reconciliação em caso de divergências.  
- **MVP (6 meses / 8 devs)**: tudo marcado **[Now]** é essencial; **Campaigns** e **Cache** ficam para pós-MVP (**[Later]**).
