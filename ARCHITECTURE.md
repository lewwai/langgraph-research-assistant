# Research Assistant Architecture

The assistant answers warehouse inventory questions from a small collection of local summaries of Odoo 18.0 documentation. It uses LangGraph to coordinate the workflow, Gemini 3.5 Flash-Lite to plan and draft answers, and SQLite to preserve conversation state. The [README](README.md) includes setup instructions and demo commands.

## Graph

```mermaid
flowchart TD
    start([Start of turn]) --> planner["Planner"]
    planner -->|Search| search["Search · search_sources()"]
    planner -->|Reuse evidence or clarify| responder["Responder"]
    search -->|Matches found| fetch["Fetch · fetch_document()"]
    search -->|No matches| responder
    fetch --> responder
    responder --> finish([End of turn])
```

Planner reads recent messages and excerpts from saved evidence. Gemini returns a structured decision, and LangGraph follows the corresponding conditional edge. A new warehouse question usually goes through both tools. A follow-up such as “Turn that into a checklist” can go directly to Responder if Planner selects saved evidence. If the question needs clarification, Responder asks the clarification question. If there are no matches, it explains that the collection lacks readable sources for the question.

## Design decisions and trade-offs

- **Local retrieval.** Search ranks catalog entries by word overlap and returns up to three IDs. Fetch reads each matching Markdown summary and records file errors individually. This makes the demo reproducible and allows the answer to continue with the remaining sources if a file is missing. Coverage is limited to the curated collection, and keyword matching can miss relevant sources when the question uses different wording.
- **Citations checked in Python.** Gemini returns answer blocks with source IDs. Python checks each block’s IDs against the evidence selected or successfully fetched for that turn. It then assigns citation numbers and uses the original URLs stored in the catalog. An invalid or missing citation triggers a fallback message. Checking an ID verifies the source was available to the model. The reader can follow the link to check whether the source supports the claim.
- **Conversation state in SQLite.** LangGraph’s `SqliteSaver` checkpoints messages and retrieved documents to a local file. The CLI passes a `thread_id` to identify the conversation. Using the same database and thread ID after a restart restores the state. Planner receives a bounded slice of history and saved evidence, while Responder receives only the evidence active for that turn. SQLite keeps setup simple for a single-user terminal demo.

## A challenge I worked through

During a live run, Search and Fetch both succeeded, but Gemini returned a server error while Responder was drafting the answer. I enabled up to two retries for transient API errors and updated the terminal to report the failing node and HTTP status. A simulated temporary failure confirmed that the Responder could retry without rerunning retrieval. The same question then ran successfully against Gemini and returned an answer with two citations.

## What I would improve

I would add an evidence review node before Responder. It would check which parts of the question the retrieved or reused documents cover. If a part is missing, a conditional edge would send a more targeted query back to Search once and merge any new evidence with what the turn already has. Responder would then answer what the evidence supports and identify any gaps that remain.

That extra pass costs time and another model call, so I would compare it with the current graph on paraphrased questions, follow-ups, and questions the collection cannot answer. I would measure how often the second search finds useful evidence and check whether each citation supports its claim.
