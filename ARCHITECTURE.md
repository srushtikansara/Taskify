# Tcules Meeting Action Tracker - System Architecture

## 1. High-level architecture

```mermaid
flowchart LR
    U[Team member / Admin<br/>Browser] -->|HTTPS| FE
    subgraph SVC[Single FastAPI service - Render / Docker]
        FE[Static SPA<br/>static/index.html<br/>HTML + CSS + vanilla JS]
        API[REST API<br/>app/main.py]
        AUTH[Auth and RBAC<br/>JWT + PBKDF2<br/>app/auth.py]
        EXT[Text extractor<br/>app/extractor.py]
        DB[(SQLite<br/>users - meetings<br/>tasks - activity)]
        FE -->|fetch /api/* + Bearer token| API
        API --> AUTH
        API --> EXT
        API --> DB
        AUTH --> DB
    end
    EXT -. optional, if GEMINI_API_KEY set .-> G[Google Gemini API]
    EXT -->|default| R[Rule-based parser<br/>regex + date parser]
    G -. on error / no key .-> R
```

## 2. Core workflow - notes to tracked tasks

```mermaid
sequenceDiagram
    actor User
    participant UI as Browser SPA
    participant API as FastAPI
    participant X as Extractor
    participant DB as SQLite
    User->>UI: Paste meeting notes, click Extract
    UI->>API: POST /api/extract (JWT)
    API->>X: notes + team member names
    X-->>API: tasks (title, owner, deadline, priority)
    API-->>UI: Preview only - nothing saved yet
    User->>UI: Review / edit tasks, click Save
    UI->>API: POST /api/meetings (notes + confirmed tasks)
    API->>DB: INSERT meeting, tasks, activity log (one transaction)
    User->>UI: Drag card To Do -> In Progress -> Completed
    UI->>API: PATCH /api/tasks/{id}
    API->>API: Authorize: owner / creator / meeting creator / admin
    API->>DB: UPDATE task + INSERT activity
    API-->>UI: 200 OK (or 403 if not allowed)
```

## 3. Data model

```mermaid
erDiagram
    USERS ||--o{ MEETINGS : creates
    MEETINGS ||--o{ TASKS : contains
    USERS ||--o{ TASKS : owns
    USERS ||--o{ ACTIVITY : performs
    MEETINGS ||--o{ ACTIVITY : "logged in"
    TASKS ||--o{ ACTIVITY : "logged in"
    USERS { int id PK string email string name string password_hash string role }
    MEETINGS { int id PK string title string meeting_date text notes int created_by FK }
    TASKS { int id PK int meeting_id FK string title int owner_id FK string owner_name string deadline string priority string status string source_text }
    ACTIVITY { int id PK int user_id FK int meeting_id int task_id string action string detail }
```

## 4. Authorization rules

| Action | Member | Admin |
|---|---|---|
| View all tasks, meetings, activity | yes | yes |
| Create meeting / extract tasks | yes | yes |
| Edit or move a task | only if owner, creator, or meeting creator | any task |
| Delete a meeting | only own meetings | any |
| Change user roles | no | yes |

## 5. Scaling path

```mermaid
flowchart LR
    LB[Load balancer] --> A1[API replica 1]
    LB --> A2[API replica 2]
    LB --> A3[API replica N]
    A1 & A2 & A3 --> PG[(PostgreSQL)]
    A1 & A2 & A3 --> Q[[Job queue<br/>Redis + worker]]
    Q --> W[Extraction worker<br/>LLM calls]
    A1 & A2 & A3 --> C[(Cache for /stats)]
```

JWT auth is stateless, so replicas need no sticky sessions. Swap SQLite for Postgres, move slow LLM extraction to a background worker, and cache dashboard stats.
