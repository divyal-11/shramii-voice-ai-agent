"""Command-line interface for running Shramii simulations, 8 test cases, and LangSmith traces."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from shramii.config import get_settings
from shramii.db.memory import InMemoryLogStore, InMemoryScheduleStore
from shramii.db.mongo import MongoRepository
from shramii.db.postgres import PostgresRepository
from shramii.graph.workflow import build_workflow
from shramii.llm import configure_langsmith, get_chat_model
from shramii.rag.faq_rag import FAQRetriever
from shramii.schemas import SlotCode
from shramii.test_scenarios import (
    FALLBACK_MOCK_FAQ,
    HAPPY_PATH_INPUTS,
    TEST_CASE_INPUTS,
    build_mock_seed,
)

console = Console(width=140)


def _load_retriever(settings: Any) -> FAQRetriever:
    faq_path = Path(settings.RAG_FAQ_PATH)
    if faq_path.exists():
        return FAQRetriever.from_file(
            faq_path,
            min_similarity=settings.RAG_MIN_SIMILARITY,
            embedding_model_name=settings.EMBEDDING_MODEL,
            enable_dense=True,
        )
    console.print(
        f"[yellow]Note:[/yellow] {faq_path} not found; using built-in mock FAQ."
    )
    return FAQRetriever.from_markdown(
        FALLBACK_MOCK_FAQ, min_similarity=settings.RAG_MIN_SIMILARITY
    )


def _initial_state_from_visit(
    visit: dict[str, Any],
    *,
    run_id: str,
    test_case_id: str | None,
    dtmf_inputs: list[str | None],
    free_text_reply: str | None,
    langsmith_run_id: str | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "session_id": f"SES-{run_id}-{visit['visit_id']}",
        "test_case_id": test_case_id,
        "visit_id": visit["visit_id"],
        "customer_id": visit["customer_id"],
        "customer_name": visit.get("customer_name", visit["customer_id"]),
        "preferred_language": visit.get("preferred_language", "en"),
        "visit_date": str(visit["visit_date"]),
        "original_slot_code": visit["original_slot_code"],
        "assigned_technician_id": visit.get("assigned_technician_id"),
        "appliance_type": visit["appliance_type"],
        "reported_issue": visit.get("reported_issue"),
        "address_landmark": visit.get("address_landmark"),
        "do_not_call_existing": bool(visit.get("do_not_call", False)),
        "dtmf_inputs": dtmf_inputs,
        "free_text_reply": free_text_reply,
        "transcript": [],
        "call_records": [],
        "decision_logs": [],
        "rag_lookups": [],
        "langsmith_run_id": langsmith_run_id,
    }


def _make_stores(live: bool, visit_date: Any) -> tuple[Any, Any]:
    settings = get_settings()
    if live:
        pg = PostgresRepository(settings=settings)
        mg = MongoRepository(settings=settings)
        mg.ensure_indexes()
        return pg, mg
    seed = build_mock_seed(visit_date)
    return (
        InMemoryScheduleStore(
            technicians=seed["technicians"],
            visits=seed["visits"],
            waiting_list=seed["waiting_list"],
        ),
        InMemoryLogStore(),
    )


def _cmd_run_cases(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.live and getattr(args, "reset_db", False):
        pg = PostgresRepository(settings=settings)
        pg.reset_demo_data(
            Path("db/postgres/schema.sql"), Path("db/postgres/seed.sql")
        )
        console.print("[green]Reset PostgreSQL demo tables to fresh mock seed.[/green]")
    visit_date = settings.target_schedule_date
    use_llm = args.use_llm
    configure_langsmith(settings)
    llm = get_chat_model(settings) if use_llm else None
    retriever = _load_retriever(settings)
    schedule_store, log_store = _make_stores(args.live, visit_date)

    run_id = f"run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    graph = build_workflow(
        schedule_store=schedule_store,
        log_store=log_store,
        rag_retriever=retriever,
        llm=llm,
        max_dtmf_retries=settings.MAX_DTMF_RETRIES,
        max_no_answer_retries=settings.MAX_NO_ANSWER_RETRIES,
    )

    scenarios: list[tuple[str, dict[str, Any]]] = list(TEST_CASE_INPUTS.items())
    if args.include_happy:
        scenarios.extend(HAPPY_PATH_INPUTS.items())

    # Evaluate TC-05 first while MORNING_1 is still 3/3 full, before TC-01..TC-03 vacate slots.
    if not args.live:
        ordered = [s for s in scenarios if s[0] == "TC-05"] + [
            s for s in scenarios if s[0] != "TC-05"
        ]
    else:
        ordered = [s for s in scenarios if s[0] == "TC-05"] + [
            s for s in scenarios if s[0] != "TC-05"
        ]

    results: list[dict[str, Any]] = []
    table = Table(
        title=f"Shramii Test Cases ({run_id}) | live_db={args.live} | llm={use_llm}",
        show_lines=False,
    )
    table.add_column("Case", style="cyan", no_wrap=True)
    table.add_column("Status", style="bold", no_wrap=True)
    table.add_column("Tech/Slot", no_wrap=True)
    table.add_column("Tag", style="magenta", no_wrap=True)
    table.add_column("One-Line Reason")

    # Display in original TC-01..TC-08 order after executing TC-05 while slots are full.
    display_rows: dict[str, list[tuple[str, str, str, str, str]]] = {}

    for case_id, spec in ordered:
        visit = schedule_store.fetch_visit_by_id(spec["visit_id"])
        if not visit:
            console.print(f"[red]Visit {spec['visit_id']} missing for {case_id}![/red]")
            return 1
        ls_run_id = str(uuid.uuid4())
        state = _initial_state_from_visit(
            visit,
            run_id=run_id,
            test_case_id=case_id,
            dtmf_inputs=list(spec["dtmf_inputs"]),
            free_text_reply=spec["free_text_reply"],
            langsmith_run_id=ls_run_id,
        )
        out = graph.invoke(
            state,
            config={
                "run_id": ls_run_id,
                "run_name": f"shramii_{case_id.lower()}",
                "tags": ["shramii", case_id, "live" if args.live else "dry_run"],
                "metadata": {"run_id": run_id, "test_case_id": case_id},
            },
        )
        dec = out.get("decision") or {}
        promo = out.get("waitlist_promotion")
        assign = f"{dec.get('technician_id') or '-'}/{dec.get('slot_code') or '-'}"
        bucket = [
            (
                case_id,
                str(dec.get("schedule_status") or "-"),
                assign,
                dec.get("human_queue_tag") or "-",
                dec.get("reason") or "",
            )
        ]
        if promo:
            bucket.append(
                (
                    f"{case_id}+WL",
                    "waitlist_assigned",
                    f"{promo.get('technician_id')}/{promo.get('slot_code')}",
                    "-",
                    promo.get("reason") or "",
                )
            )
        display_rows[case_id] = bucket
        results.append(
            {
                "case_id": case_id,
                "title": spec["title"],
                "visit_id": spec["visit_id"],
                "langsmith_run_id": ls_run_id,
                "call_outcome": out.get("call_outcome"),
                "extracted_details": out.get("extracted_details"),
                "rag_lookups": out.get("rag_lookups"),
                "decision": dec,
                "waitlist_promotion": promo,
            }
        )

    for case_id, _ in scenarios:
        for row in display_rows.get(case_id, []):
            table.add_row(*row)
    results.sort(key=lambda r: [c for c, _ in scenarios].index(r["case_id"]))

    console.print(table)
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        console.print(f"[green]Saved JSON results to {out_path}[/green]")
    return 0


def _cmd_demo_traces(_args: argparse.Namespace) -> int:
    """Emit 1 real successful LangGraph trace and 1 real failed trace to LangSmith."""
    settings = get_settings()
    tracing_on = configure_langsmith(settings)
    if not tracing_on:
        console.print("[red]LANGSMITH_API_KEY / LANGSMITH_TRACING not configured in .env.[/red]")
        return 1

    visit_date = settings.target_schedule_date
    seed = build_mock_seed(visit_date)
    store = InMemoryScheduleStore(
        technicians=seed["technicians"],
        visits=seed["visits"],
        waiting_list=seed["waiting_list"],
    )
    logs = InMemoryLogStore()
    retriever = _load_retriever(settings)
    llm = get_chat_model(settings)
    run_id = f"trace-demo-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"

    # 1. SUCCESSFUL TRACE (Hindi happy path through Groq + LangGraph)
    ok_graph = build_workflow(
        schedule_store=store,
        log_store=logs,
        rag_retriever=retriever,
        llm=llm,
        strict_llm=True,
    )
    ok_run_id = str(uuid.uuid4())
    ok_spec = HAPPY_PATH_INPUTS["HP-HI"]
    ok_visit = store.fetch_visit_by_id(ok_spec["visit_id"])
    assert ok_visit is not None
    ok_state = _initial_state_from_visit(
        ok_visit,
        run_id=run_id,
        test_case_id="TRACE-SUCCESS-HI",
        dtmf_inputs=list(ok_spec["dtmf_inputs"]),
        free_text_reply=ok_spec["free_text_reply"],
        langsmith_run_id=ok_run_id,
    )
    ok_out = ok_graph.invoke(
        ok_state,
        config={
            "run_id": ok_run_id,
            "run_name": "shramii_demo_success_trace",
            "tags": ["shramii", "demo", "success", "hindi"],
            "metadata": {"demo_type": "successful_trace", "run_id": run_id},
        },
    )
    console.print(f"[green]SUCCESS TRACE COMPLETED[/green] run_id={ok_run_id}")
    console.print(f"Decision: {ok_out['decision']['reason']}")

    # 2. FAILED TRACE (Controlled Groq model error so LangSmith captures ERROR status + traceback)
    bad_llm = get_chat_model(settings, model="nonexistent-groq-model-for-failed-trace", max_retries=0)
    fail_graph = build_workflow(
        schedule_store=store,
        log_store=logs,
        rag_retriever=retriever,
        llm=bad_llm,
        strict_llm=True,
    )
    fail_run_id = str(uuid.uuid4())
    fail_visit = store.fetch_visit_by_id("VISIT-004")
    assert fail_visit is not None
    fail_state = _initial_state_from_visit(
        fail_visit,
        run_id=run_id,
        test_case_id="TRACE-FAILED-DEMO",
        dtmf_inputs=["3"],
        free_text_reply="Move my visit to evening please.",
        langsmith_run_id=fail_run_id,
    )
    try:
        fail_graph.invoke(
            fail_state,
            config={
                "run_id": fail_run_id,
                "run_name": "shramii_demo_failed_trace",
                "tags": ["shramii", "demo", "failed", "controlled_error"],
                "metadata": {"demo_type": "failed_trace", "run_id": run_id},
            },
        )
        console.print("[yellow]Warning: expected controlled failure did not raise.[/yellow]")
    except Exception as exc:
        console.print(
            f"[red]FAILED TRACE CAPTURED (expected)[/red] run_id={fail_run_id} | error={type(exc).__name__}: {exc}"
        )

    # Flush LangSmith background uploads & try generating share links
    try:
        from langsmith import Client

        client = Client(api_key=settings.LANGSMITH_API_KEY, api_url=settings.LANGSMITH_ENDPOINT)
        client.flush()
        console.print(f"\nLangSmith Project: [bold]{settings.LANGSMITH_PROJECT}[/bold]")
        for label, rid in [("SUCCESS", ok_run_id), ("FAILED", fail_run_id)]:
            try:
                url = client.read_run(rid).url
                console.print(f"  {label}: {url}")
            except Exception:
                console.print(f"  {label}: run_id={rid} (view in LangSmith project '{settings.LANGSMITH_PROJECT}')")
    except Exception as exc:
        console.print(f"[yellow]Note checking LangSmith URLs: {exc}[/yellow]")
    return 0


def _cmd_mermaid(_args: argparse.Namespace) -> int:
    graph = build_workflow()
    print(graph.get_graph().draw_mermaid())
    return 0


def run_interactive_session(
    *,
    visit: dict[str, Any],
    dtmf_inputs: list[str | None],
    initial_free_text: str | None,
    chosen_dtmf: str | None,
    prompt_fn: Any,
    schedule_store: Any,
    log_store: Any,
    retriever: FAQRetriever,
    llm: Any | None,
    run_id: str,
    max_dtmf_retries: int,
    max_no_answer_retries: int,
) -> dict[str, Any]:
    """Collect FAQ & clarification turns WITHOUT premature persistence, then invoke graph ONCE."""
    from shramii.agents.detail_agent import run_detail_agent

    field_prompts = {
        "appliance_problem": "What is the appliance problem?",
        "address_landmark": "What is your nearest address landmark?",
        "preferred_slot_code": "Which time slot do you prefer? (MORNING_1 9-11 AM, MORNING_2 11 AM-1 PM, AFTERNOON 2-4 PM, EVENING 4-6 PM)",
    }

    detail_parts: list[str] = []
    chronological_turns: list[dict[str, Any]] = []
    faq_lookups_collected: list[dict[str, Any]] = []
    preview_rag_escalated = False

    current_turn_text = (initial_free_text or "").strip() or None
    if chosen_dtmf in {"1", "3"}:
        call_outcome = "confirmed" if chosen_dtmf == "1" else "reschedule_requested"
        for _ in range(3):
            if current_turn_text:
                chronological_turns.append(
                    {
                        "role": "customer",
                        "message": current_turn_text,
                        "dtmf_key": None,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )

            # Inspect the latest turn independently so an answered FAQ-only question
            # never gets glued onto later repair details or re-queried.
            turn_preview = (
                run_detail_agent(
                    {
                        "run_id": run_id,
                        "session_id": f"PREVIEW-{visit['visit_id']}",
                        "visit_id": visit["visit_id"],
                        "customer_id": visit["customer_id"],
                        "call_outcome": call_outcome,
                        "appliance_type": visit["appliance_type"],
                        "original_slot_code": visit["original_slot_code"],
                        "address_landmark": visit.get("address_landmark"),
                        "preferred_language": visit.get("preferred_language", "en"),
                        "reported_issue": visit.get("reported_issue"),
                        "free_text_reply": current_turn_text,
                    },
                    llm=llm,
                )
                if current_turn_text
                else None
            )
            turn_ext = (turn_preview or {}).get("extracted_details") or {}
            turn_question = (turn_ext.get("customer_question") or "").strip()
            is_faq_only_turn = bool(
                current_turn_text
                and turn_question
                and not turn_ext.get("appliance_problem")
                and not turn_ext.get("safety_hazard")
                and not turn_ext.get("do_not_call")
                and turn_ext.get("intent_override") in {None, "none"}
                and not turn_ext.get("preferred_slot_code")
                and not turn_ext.get("slot_is_ambiguous")
            )

            if turn_question:
                try:
                    faq_res = retriever.answer_question(
                        turn_question,
                        language=turn_ext.get("language_detected", "en"),
                        llm=llm,
                    )
                    faq_dict = faq_res.model_dump(mode="json")
                except Exception as exc:
                    # Issue 2: never crash before persisting the customer's call response.
                    faq_dict = {
                        "query": turn_question,
                        "matched": False,
                        "score": 0.0,
                        "sources": [],
                        "answer": (
                            "I couldn't check our FAQ right now due to a temporary system issue. "
                            "I am passing your question to a human specialist."
                        ),
                        "escalated": True,
                    }
                    preview_rag_escalated = True
                    console.print(f"[yellow]FAQ lookup error ({type(exc).__name__}); escalating to human.[/yellow]")
                faq_lookups_collected.append(faq_dict)
                console.print(f"Agent (FAQ): {faq_dict['answer']}")
                chronological_turns.append(
                    {
                        "role": "agent",
                        "message": faq_dict["answer"],
                        "dtmf_key": None,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
                if faq_dict["escalated"]:
                    preview_rag_escalated = True
                    if current_turn_text and not detail_parts:
                        detail_parts.append(current_turn_text)
                    break

            if current_turn_text and not is_faq_only_turn:
                detail_parts.append(current_turn_text)

            combined_details = ". ".join(detail_parts) if detail_parts else None
            preview = run_detail_agent(
                {
                    "run_id": run_id,
                    "session_id": f"PREVIEW-{visit['visit_id']}",
                    "visit_id": visit["visit_id"],
                    "customer_id": visit["customer_id"],
                    "call_outcome": call_outcome,
                    "appliance_type": visit["appliance_type"],
                    "original_slot_code": visit["original_slot_code"],
                    "address_landmark": visit.get("address_landmark"),
                    "preferred_language": visit.get("preferred_language", "en"),
                    "reported_issue": None,
                    "free_text_reply": combined_details,
                },
                llm=llm,
            )
            extracted = preview.get("extracted_details") or {}
            if (
                preview.get("error")
                or extracted.get("safety_hazard")
                or extracted.get("do_not_call")
                or extracted.get("intent_override") == "cancel"
            ):
                break
            missing = [f for f in (extracted.get("missing_fields") or []) if f in field_prompts]
            if not missing and not extracted.get("needs_clarification"):
                break
            ask_field = missing[0] if missing else "preferred_slot_code"
            q_text = field_prompts[ask_field]
            chronological_turns.append(
                {
                    "role": "agent",
                    "message": q_text,
                    "dtmf_key": None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            )
            extra = str(prompt_fn(q_text)).strip()
            if not extra:
                break
            current_turn_text = extra

    final_free_text = ". ".join(detail_parts) if detail_parts else None
    graph = build_workflow(
        schedule_store=schedule_store,
        log_store=log_store,
        rag_retriever=retriever,
        llm=llm,
        max_dtmf_retries=max_dtmf_retries,
        max_no_answer_retries=max_no_answer_retries,
    )
    init_state = _initial_state_from_visit(
        visit,
        run_id=run_id,
        test_case_id="INTERACTIVE",
        dtmf_inputs=dtmf_inputs,
        free_text_reply=final_free_text,
    )
    if preview_rag_escalated and not final_free_text:
        init_state["free_text_reply"] = initial_free_text
    out = graph.invoke(init_state)

    # Rebuild transcript in true chronological order (calling -> FAQ/clarification turns -> final reply)
    # and store answered FAQ lookups in the single saved MongoDB session.
    if chronological_turns:
        base_turns = list(out.get("transcript") or [])
        calling_prefix = [t for t in base_turns[:3]]
        final_tail = [base_turns[-1]] if len(base_turns) > 3 and base_turns[-1].get("role") == "agent" else []
        merged = [
            {**t, "turn": idx}
            for idx, t in enumerate(
                calling_prefix + chronological_turns + final_tail,
                start=1,
            )
        ]
        out["transcript"] = merged
        if faq_lookups_collected and not out.get("rag_lookups"):
            out["rag_lookups"] = faq_lookups_collected
        session_id = f"SES-{run_id}-{visit['visit_id']}"
        saved = log_store.find_session(session_id) if log_store is not None else None
        if saved is not None:
            saved["transcript"] = merged
            if faq_lookups_collected and not saved.get("rag_lookups"):
                saved["rag_lookups"] = faq_lookups_collected
            log_store.save_call_session(saved)
    return out


def _cmd_simulate(args: argparse.Namespace) -> int:
    settings = get_settings()
    visit_date = settings.target_schedule_date
    configure_langsmith(settings)
    llm = get_chat_model(settings) if args.use_llm else None
    retriever = _load_retriever(settings)
    schedule_store, log_store = _make_stores(args.live, visit_date)
    visit = schedule_store.fetch_visit_by_id(args.visit_id)
    if not visit:
        console.print(f"[red]Visit {args.visit_id} not found.[/red]")
        return 1

    # Issue 9: honor existing Do-Not-Call BEFORE displaying the calling menu.
    if visit.get("do_not_call"):
        console.print(
            f"[yellow]Suppressed outbound call:[/yellow] {visit.get('customer_name')} "
            f"({visit['customer_id']}) is on the Do-Not-Call list."
        )
        return 0

    console.print(f"[bold]Calling {visit.get('customer_name')} ({visit['visit_id']} - {visit['appliance_type']})[/bold]")
    dtmf_inputs: list[str | None] = []
    chosen_dtmf: str | None = None
    invalid_tries = 0
    no_answer_tries = 0
    while True:
        console.print("Agent: Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.")
        raw = input("Your keypad / reply (blank for no answer): ").strip()
        if not raw or raw.lower() in {"no_answer", "timeout", "voicemail"}:
            dtmf_inputs.append(None)
            no_answer_tries += 1
            if no_answer_tries >= settings.MAX_NO_ANSWER_RETRIES:
                break
            console.print("[yellow]No answer recorded — retrying...[/yellow]")
            continue
        dtmf_inputs.append(raw)
        if raw in {"1", "2", "3"}:
            chosen_dtmf = raw
            break
        from shramii.agents.detail_agent import is_dnd_request

        if is_dnd_request(raw):
            break
        invalid_tries += 1
        if invalid_tries >= settings.MAX_DTMF_RETRIES:
            break
        console.print(f"[yellow]Invalid option '{raw}' — please try again.[/yellow]")

    free_text: str | None = None
    if chosen_dtmf in {"1", "3"}:
        free_text = input("Follow-up (problem, landmark, slot — Hindi/English/Hinglish): ").strip() or None

    run_id = f"sim-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    out = run_interactive_session(
        visit=visit,
        dtmf_inputs=dtmf_inputs,
        initial_free_text=free_text,
        chosen_dtmf=chosen_dtmf,
        prompt_fn=lambda q: input(f"Agent: {q}\nYou: "),
        schedule_store=schedule_store,
        log_store=log_store,
        retriever=retriever,
        llm=llm,
        run_id=run_id,
        max_dtmf_retries=settings.MAX_DTMF_RETRIES,
        max_no_answer_retries=settings.MAX_NO_ANSWER_RETRIES,
    )

    console.print("\n[bold cyan]Conversation Summary[/bold cyan]")
    for turn in out.get("transcript") or []:
        role = turn.get("role", "system").capitalize()
        console.print(f"  {role}: {turn.get('message')}")
    console.print_json(data={"decision": out.get("decision"), "waitlist_promotion": out.get("waitlist_promotion")})
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shramii",
        description="Shramii AI Repair Visit Coordinator CLI.",
    )
    parser.add_argument(
        "--check-contract",
        action="store_true",
        help="Validate configuration and contract schema imports.",
    )
    sub = parser.add_subparsers(dest="command")

    p_cases = sub.add_parser("run-cases", help="Run all 8 mandatory test cases.")
    p_cases.add_argument("--live", action="store_true", help="Persist to live PostgreSQL + MongoDB.")
    p_cases.add_argument("--reset-db", action="store_true", help="Reset & re-seed PostgreSQL before --live run.")
    p_cases.add_argument("--use-llm", action="store_true", help="Use Groq LLM for extraction & RAG.")
    p_cases.add_argument("--include-happy", action="store_true", help="Also run English & Hindi happy-path visits (total 10).")
    p_cases.add_argument("--json-out", type=str, default=None, help="Optional path to export JSON results.")
    p_cases.set_defaults(func=_cmd_run_cases)

    p_reset = sub.add_parser("reset-db", help="Truncate and re-seed PostgreSQL demo tables.")
    p_reset.set_defaults(
        func=lambda _args: (
            PostgresRepository(settings=get_settings()).reset_demo_data(
                Path("db/postgres/schema.sql"), Path("db/postgres/seed.sql")
            )
            or console.print("[green]PostgreSQL reset to fresh mock seed.[/green]")
            or 0
        )
    )

    p_traces = sub.add_parser("demo-traces", help="Send 1 successful and 1 failed trace to LangSmith.")
    p_traces.set_defaults(func=_cmd_demo_traces)

    p_mermaid = sub.add_parser("mermaid", help="Print the compiled LangGraph Mermaid diagram.")
    p_mermaid.set_defaults(func=_cmd_mermaid)

    p_sim = sub.add_parser("simulate", help="Interactive text simulation for one visit.")
    p_sim.add_argument("--visit-id", default="VISIT-009")
    p_sim.add_argument("--live", action="store_true")
    p_sim.add_argument("--use-llm", action="store_true")
    p_sim.set_defaults(func=_cmd_simulate)

    args = parser.parse_args(argv)
    if args.check_contract:
        settings = get_settings()
        slots = [slot.value for slot in SlotCode]
        print(
            f"Contract OK | model={settings.GROQ_MODEL} | "
            f"schedule_date={settings.target_schedule_date} | slots={slots}"
        )
        return 0
    if hasattr(args, "func"):
        return int(args.func(args))
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
