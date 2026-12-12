"""Run the research graph from a terminal and show the nodes it visits."""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from langchain_core.exceptions import ModelError
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph.state import CompiledStateGraph

from gemini import MODEL_NAME
from research_graph import build_graph
from tools import DEFAULT_CATALOG_PATH


DEFAULT_DB_PATH = Path(__file__).resolve().with_name("research.sqlite3")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local research assistant.")
    parser.add_argument("question", nargs="?", help="Run one question and exit.")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_PATH)
    parser.add_argument("--thread", default="terminal", help="Conversation ID to start or resume.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite checkpoint file.")
    args = parser.parse_args()

    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        parser.error("Set GOOGLE_API_KEY in this terminal before running the app.")
    model = ChatGoogleGenerativeAI(
        model=MODEL_NAME, api_key=api_key, vertexai=False, timeout=30, max_retries=3
    )
    try:
        with SqliteSaver.from_conn_string(str(args.db)) as checkpointer:
            graph = build_graph(model, args.catalog, checkpointer=checkpointer)
            return run_session(graph, args.thread, args.question)
    except sqlite3.Error as error:
        print(f"SQLite error for {args.db}: {error}", file=sys.stderr)
        return 1


def run_session(
    graph: CompiledStateGraph, thread_id: str, initial_question: str | None
) -> int:
    config = {"configurable": {"thread_id": thread_id}}
    question = initial_question
    if initial_question is None:
        print("Enter a research question. Type 'exit' to quit.")

    while True:
        if initial_question is None:
            try:
                question = input("\nQuestion: ")
            except (EOFError, KeyboardInterrupt):
                return 0
            if question.strip().casefold() == "exit":
                return 0

        model_stage = "Planner"
        try:
            for update in graph.stream(
                {"messages": [HumanMessage(content=question)]},
                config,
                stream_mode="updates",
                durability="sync",
            ):
                for node, changes in update.items():
                    print(f"\n{node.capitalize()}")
                    if node == "planner":
                        print(f"Route: {changes['plan']['action']}")
                        model_stage = "Responder"
                    elif node == "search":
                        print("search_sources:", ", ".join(changes["candidate_ids"]) or "no matches")
                    elif node == "fetch":
                        loaded_ids = ", ".join(changes["active_evidence_ids"])
                        print("fetch_document:", loaded_ids or "no files loaded")
                    elif node == "responder":
                        print(changes["messages"][-1].content)
        except (ModelError, ChatGoogleGenerativeAIError) as error:
            status = getattr(error, "code", None) or getattr(error.__cause__, "code", None)
            details = f"HTTP {status}" if isinstance(status, int) else type(error).__name__
            print(f"{model_stage}: Gemini request failed ({details}).", file=sys.stderr)
            if initial_question is not None:
                return 1

        if initial_question is not None:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
