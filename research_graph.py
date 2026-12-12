"""Define the LangGraph workflow for the local research assistant."""

import json
import re
from functools import partial
from pathlib import Path
from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.state import CompiledStateGraph
from pydantic import ValidationError

from gemini import PLANNER_PROMPT, RESPONDER_PROMPT, PlanningDecision, ResearchAnswer
from tools import DEFAULT_CATALOG_PATH, fetch_document, search_sources


class Plan(TypedDict):
    action: Literal["search", "reuse", "clarify"]
    query: NotRequired[str]
    question: NotRequired[str]


class ResearchState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    plan: Plan
    candidate_ids: list[str]
    evidence_by_id: dict[str, dict[str, str]]
    active_evidence_ids: list[str]
    fetch_failures: dict[str, str]


def conversation_context(state: ResearchState) -> list[dict[str, str]]:
    """Send a limited window of conversation to the model."""
    return [
        {"role": message.type, "text": message.text[:2000]}
        for message in state["messages"][-6:]
    ]


def planner(
    state: ResearchState, *, model: Runnable[list[AnyMessage], PlanningDecision]
) -> ResearchState:
    """Choose a route and verify any source IDs selected for reuse."""
    question = state["messages"][-1].text.strip()
    updates: ResearchState = {
        "plan": {"action": "search", "query": question},
        "candidate_ids": [],
        "active_evidence_ids": [],
        "fetch_failures": {},
    }
    if not question:
        updates["plan"] = {"action": "clarify", "question": "What would you like to research?"}
        return updates

    saved_evidence = list(state.get("evidence_by_id", {}).values())[-6:]
    documents = [
        {"id": source["id"], "title": source["title"], "excerpt": source["text"][:1000]}
        for source in saved_evidence
    ]
    payload = {"conversation": conversation_context(state), "saved_documents": documents}
    try:
        decision = model.invoke([
            SystemMessage(PLANNER_PROMPT),
            HumanMessage(json.dumps(payload)),
        ])
    except (OutputParserException, ValidationError):
        return updates

    updates["plan"]["query"] = decision.search_query.strip() or question
    if decision.action == "clarify" and decision.clarification.strip():
        updates["plan"] = {"action": "clarify", "question": decision.clarification.strip()}
    elif decision.action == "reuse":
        valid_ids = {source["id"] for source in documents}
        if decision.source_ids and valid_ids.issuperset(decision.source_ids):
            updates["plan"] = {"action": "reuse"}
            updates["active_evidence_ids"] = list(dict.fromkeys(decision.source_ids))
    return updates


def search(state: ResearchState, *, catalog_path: Path) -> ResearchState:
    return {"candidate_ids": search_sources(state["plan"]["query"], catalog_path=catalog_path)}


def fetch(state: ResearchState, *, catalog_path: Path) -> ResearchState:
    evidence = state.get("evidence_by_id", {}).copy()
    active_ids = []
    failures = {}
    for source_id in state["candidate_ids"]:
        try:
            document = fetch_document(source_id, catalog_path=catalog_path)
        except (OSError, UnicodeError, KeyError) as error:
            failures[source_id] = type(error).__name__
            continue
        evidence[source_id] = document
        active_ids.append(source_id)

    return {
        "evidence_by_id": evidence,
        "active_evidence_ids": active_ids,
        "fetch_failures": failures,
    }


def render_answer(answer: ResearchAnswer, sources: dict[str, dict[str, str]]) -> str:
    """Assign citation numbers using only source IDs available for this turn."""
    if answer.coverage == "insufficient":
        return "The available sources do not contain enough information to answer this question."

    citation_numbers: dict[str, int] = {}
    lines = []
    for block in answer.blocks:
        text = block.text.strip()
        if (
            not text
            or not block.source_ids
            or any(source_id not in sources for source_id in block.source_ids)
            or re.search(r"https?://|www\.|\[\d", text, re.IGNORECASE)
        ):
            return "I couldn't verify the citations for this answer. Try rephrasing the question."
        markers = []
        for source_id in dict.fromkeys(block.source_ids):
            number = citation_numbers.setdefault(source_id, len(citation_numbers) + 1)
            markers.append(f"[{number}]")
        lines.append(f"{text} {' '.join(markers)}")

    if not lines:
        return "I couldn't verify the citations for this answer. Try rephrasing the question."
    if answer.coverage == "partial":
        lines.append("The available sources only cover part of your question.")
    citations = [
        f"[{number}] {sources[source_id]['title']} ({sources[source_id]['url']})"
        for source_id, number in citation_numbers.items()
    ]
    return "\n\n".join([*lines, "Sources\n" + "\n".join(citations)])


def responder(
    state: ResearchState, *, model: Runnable[list[AnyMessage], ResearchAnswer]
) -> ResearchState:
    """Answer from active evidence or explain why an answer is unavailable."""
    if state["plan"]["action"] == "clarify":
        return {"messages": [AIMessage(content=state["plan"]["question"])]}

    sources = {
        source_id: state["evidence_by_id"][source_id] for source_id in state["active_evidence_ids"]
    }
    if sources:
        payload = {
            "conversation": conversation_context(state),
            "documents": [
                {"id": source["id"], "title": source["title"], "text": source["text"]}
                for source in sources.values()
            ],
        }
        try:
            answer = model.invoke([
                SystemMessage(RESPONDER_PROMPT),
                HumanMessage(json.dumps(payload)),
            ])
        except (OutputParserException, ValidationError):
            reply = "The model did not return a usable sourced answer. Try rephrasing the question."
        else:
            reply = render_answer(answer, sources)
    else:
        reply = "No readable sources were found for this question."

    failures = [
        f"Could not load {source_id} ({reason})."
        for source_id, reason in state["fetch_failures"].items()
    ]
    return {"messages": [AIMessage(content="\n\n".join([reply, *failures]))]}


def build_graph(
    model: BaseChatModel,
    catalog_path: Path = DEFAULT_CATALOG_PATH,
    *,
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph:
    planning_model = model.with_structured_output(PlanningDecision, method="json_schema")
    answer_model = model.with_structured_output(ResearchAnswer, method="json_schema")
    graph = StateGraph(ResearchState)
    graph.add_node("planner", partial(planner, model=planning_model))
    graph.add_node("search", partial(search, catalog_path=catalog_path))
    graph.add_node("fetch", partial(fetch, catalog_path=catalog_path))
    graph.add_node("responder", partial(responder, model=answer_model))

    graph.add_edge(START, "planner")
    graph.add_conditional_edges(
        "planner",
        lambda state: state["plan"]["action"],
        {"search": "search", "reuse": "responder", "clarify": "responder"},
    )
    graph.add_conditional_edges(
        "search",
        lambda state: bool(state["candidate_ids"]),
        {True: "fetch", False: "responder"},
    )
    graph.add_edge("fetch", "responder")
    graph.add_edge("responder", END)
    return graph.compile(checkpointer=checkpointer)
