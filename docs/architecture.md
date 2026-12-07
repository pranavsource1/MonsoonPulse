# Architecture

## System

```mermaid
flowchart LR
    User["Dashboard and weather chat"] --> API["FastAPI /api/v1"]
    Schedule["Daily or manual refresh"] --> Graph["LangGraph weather workflow"]
    API --> Graph
    API --> Audit[("SQLite audit and forecast cache")]
    Graph --> Audit
    Graph --> JSONL["Audit JSONL export"]
    Registry["Frozen model registry"] --> Graph
    Evidence["IMD archive and optional provisional observations"] --> Graph
    Guidance["Reviewed guidance and retrieval index"] --> Graph
    Reports["Saved evaluation reports"] --> API
```

## Agent graph

The Orchestrator resolves region, date, and intent. Status requests can end after detection and verification. Advisory requests call the composer after prediction. A hard failure can route back to the responsible agent once. The response is audited after approval or fallback. [Compiled graph export](agent_graph.mmd)

```mermaid
flowchart TD
    O["Orchestrator"] --> D["Data"]
    D --> H["Detection"]
    H -->|Status| V["Verifier"]
    H -->|Forecast or advice| P["Prediction"]
    P -->|Forecast| V
    P -->|Advice| A["Decision support"]
    A --> V
    V -->|Verified| R["Audit and publish"]
    V -->|First retryable error| T["Retry responsible agent"]
    T --> V
    V -->|Unresolved conflict| F["Cautious fallback"]
    F --> R
```

## Data and evaluation

```mermaid
flowchart LR
    IMD["IMD daily grids"] --> District["District grid aggregation and quality checks"]
    Geo["Named WGS84 boundaries"] --> District
    IMD --> Detect["Monsoon evidence and phase labels"]
    Geo --> Detect
    Official["IMD onset references"] --> Detect
    District --> History["Chronological district features"]
    Detect -->|Prior-year phase folds| History
    History --> Fit["Train and tune models"]
    Fit --> Validate["Select by validation MAE"]
    Validate --> Registry["Saved forecast registry"]
    Registry --> Test["Held-out scoring"]
    Detect --> Test
    Test --> Reports["Evaluation tables and figures"]
```

## One chat request

```mermaid
sequenceDiagram
    actor User
    participant UI as React chat
    participant API as FastAPI
    participant G as Weather graph
    participant Audit as SQLite and JSONL
    User->>UI: Ask about weather in Mysuru
    UI->>API: POST /api/v1/chat
    API->>G: Resolve request and run dated tools
    G->>G: Verify evidence and select outcome
    G->>Audit: Save tool evidence and final outcome
    G-->>API: Verified result or cautious fallback
    API-->>UI: SSE token events
    API-->>UI: SSE result with citations and run ID
    UI-->>User: Display response and verifier trace link
```
