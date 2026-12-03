from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models.db_models import ChapterDB, CurriculumRecordDB, QuestionDB
from app.models.schemas import Question, QuestionOption, ErrorCategory
from app.data.seed_data import QUESTIONS_DB, CONCEPTS_DB

BLUEPRINT_COUNTS = [
    ("basic_understanding", 5, "easy"),
    ("concept_application", 5, "medium"),
    ("conceptual_reasoning", 4, "medium"),
    ("prerequisite_understanding", 4, "easy"),
    ("higher_order_thinking", 2, "hard"),
]

CATEGORY_LABELS = {
    "basic_understanding": "Basic Understanding",
    "concept_application": "Concept Application",
    "conceptual_reasoning": "Conceptual Reasoning",
    "prerequisite_understanding": "Prerequisite Understanding",
    "higher_order_thinking": "Higher-Order Thinking",
}

def _resolve_chapter_concepts(
    db: Session,
    chapter_id: Optional[str],
    concept_id: Optional[str],
    grade: int,
    subject: str
) -> Dict[str, Any]:
    """Resolves target concepts and prerequisite concepts from the SQL CIG database."""
    target_concepts: List[Dict[str, Any]] = []
    prereq_concepts: List[Dict[str, Any]] = []

    if concept_id:
        # Concept-wise mode
        rec = db.query(CurriculumRecordDB).filter_by(id=concept_id).first()
        if rec:
            target_concepts.append({
                "id": rec.id,
                "name": rec.name,
                "description": rec.description or rec.name,
                "chapter_id": rec.chapter_id,
                "subject": rec.subject or subject,
                "grade": rec.class_level or grade,
            })
        elif concept_id in CONCEPTS_DB:
            c = CONCEPTS_DB[concept_id]
            target_concepts.append({
                "id": c.id,
                "name": c.name,
                "description": c.description,
                "chapter_id": chapter_id,
                "subject": c.subject,
                "grade": c.grade_level,
            })

    if chapter_id and not target_concepts:
        # Chapter-wise mode: match by chapter_id or prefix
        ch = db.query(ChapterDB).filter_by(id=chapter_id).first()
        recs = db.query(CurriculumRecordDB).filter(
            CurriculumRecordDB.record_type == "concept",
            (CurriculumRecordDB.chapter_id == chapter_id) |
            (CurriculumRecordDB.prefix == (ch.prefix if ch else "__none__"))
        ).all()
        for r in recs[:6]:
            target_concepts.append({
                "id": r.id,
                "name": r.name,
                "description": r.description or r.name,
                "chapter_id": r.chapter_id or chapter_id,
                "subject": r.subject or subject,
                "grade": r.class_level or grade,
            })

    # Fallback to Fractions seed concepts if chapter is Fractions or nothing matched
    if not target_concepts:
        for cid, c in CONCEPTS_DB.items():
            target_concepts.append({
                "id": c.id,
                "name": c.name,
                "description": c.description,
                "chapter_id": chapter_id or "CH07_FRC",
                "subject": c.subject,
                "grade": c.grade_level,
            })

    # Resolve prerequisites from CIG edges (supports cross-grade prerequisites)
    target_ids = {c["id"] for c in target_concepts}
    edges = db.query(CurriculumRecordDB).filter_by(record_type="edge").all()
    for e in edges:
        parts = [p.strip() for p in (e.source_or_target or "").split("->")]
        if len(parts) == 2 and parts[1] in target_ids and parts[0] not in target_ids:
            pre_rec = db.query(CurriculumRecordDB).filter_by(id=parts[0]).first()
            if pre_rec:
                prereq_concepts.append({
                    "id": pre_rec.id,
                    "name": pre_rec.name,
                    "description": pre_rec.description or pre_rec.name,
                    "chapter_id": pre_rec.chapter_id,
                    "subject": pre_rec.subject or subject,
                    "grade": pre_rec.class_level or max(5, grade - 1),
                })

    # Also check CONCEPTS_DB prerequisites
    for tc in target_concepts:
        c_obj = CONCEPTS_DB.get(tc["id"])
        if c_obj:
            for pid in c_obj.prerequisites:
                if pid not in target_ids and pid in CONCEPTS_DB:
                    pc = CONCEPTS_DB[pid]
                    prereq_concepts.append({
                        "id": pc.id,
                        "name": pc.name,
                        "description": pc.description,
                        "chapter_id": chapter_id,
                        "subject": pc.subject,
                        "grade": pc.grade_level,
                    })

    if not prereq_concepts:
        # Ensure at least one prerequisite anchor exists for the 4 prerequisite questions
        prereq_concepts = [target_concepts[0]]

    return {
        "target_concepts": target_concepts,
        "prerequisite_concepts": prereq_concepts,
    }


def _build_generated_question(
    idx: int,
    cat_idx: int,
    concept: Dict[str, Any],
    category: str,
    difficulty: str,
    subject: str,
    grade: int,
    chapter_id: Optional[str]
) -> Question:
    """Builds a unique, misconception-tagged question mapped to a CIG concept_id."""
    cid = concept["id"]
    cname = concept["name"]
    desc = (concept.get("description") or cname).strip()
    cat_label = CATEGORY_LABELS.get(category, "Concept Application")
    qid = f"diag_gen_{cid}_{category}_{idx}"

    is_science = "science" in subject.lower()

    science_lenses = [
        "Observation & Curiosity",
        "Asking Questions & Forming Hypotheses",
        "Designing Fair Tests & Experiments",
        "Recording & Interpreting Evidence",
        "Connecting Science to Everyday Life",
    ]
    math_lenses = [
        "Core Definition & Properties",
        "Visual Models & Representations",
        "Step-by-Step Procedural Accuracy",
        "Detecting & Fixing Common Errors",
        "Real-World Problem Solving",
    ]
    lens = (science_lenses if is_science else math_lenses)[cat_idx % 5]

    if category == "basic_understanding":
        prompts = [
            f"[{cat_label} • {lens}] What is the primary goal of '{cname}' in Class {grade} {subject}?",
            f"[{cat_label} • {lens}] Which statement accurately describes a key principle of '{cname}'?",
            f"[{cat_label} • {lens}] When first learning '{cname}', which foundational idea should you remember?",
            f"[{cat_label} • {lens}] How does '{cname}' help us make sense of problems in {subject}?",
            f"[{cat_label} • {lens}] Which example best illustrates '{cname}' in an everyday Class {grade} context?",
        ]
        corrects = [
            f"It builds structured understanding of {cname} using clear evidence and core principles.",
            f"It connects careful observation and core rules to explain how {cname} works.",
            f"It emphasizes understanding why each step works rather than memorizing answers.",
            f"It provides a systematic way to test ideas and verify results in {subject}.",
            f"Applying {cname} step-by-step to explain or check a real-world situation.",
        ]
    elif category == "prerequisite_understanding":
        prompts = [
            f"[{cat_label} • {lens}] Before tackling '{cname}', which foundational skill must be checked first?",
            f"[{cat_label} • {lens}] Why is verifying prerequisite ideas essential before solving '{cname}' tasks?",
            f"[{cat_label} • {lens}] A learner struggles with '{cname}' due to a missing earlier skill. Which habit fixes this?",
            f"[{cat_label} • {lens}] Which baseline check ensures you are ready for '{cname}'?",
        ]
        corrects = [
            f"Confirming basic definitions, units, and relationships needed for {cname}.",
            f"Because gaps in earlier concepts cause predictable errors when scaling up to {cname}.",
            f"Reviewing the underlying foundational rule with a simple concrete example first.",
            f"Checking that all starting quantities and conditions are clearly identified.",
        ]
    elif category == "conceptual_reasoning":
        prompts = [
            f"[{cat_label} • {lens}] A classmate claims a shortcut always works for '{cname}' without checking conditions. How do you evaluate this?",
            f"[{cat_label} • {lens}] Two students get different answers on a '{cname}' task. What is the best way to find who is right?",
            f"[{cat_label} • {lens}] If one condition in a '{cname}' problem changes, what should you expect?",
            f"[{cat_label} • {lens}] Why is explaining 'why' as important as getting the final answer in '{cname}'?",
        ]
        corrects = [
            f"Test the shortcut against {cname} principles to check whether the condition actually holds.",
            f"Compare each student's intermediate steps against the core rule of {cname}.",
            f"Re-evaluate the relationship because changing conditions can alter the outcome.",
            f"Strong reasoning ensures you can transfer {cname} to unfamiliar problems accurately.",
        ]
    elif category == "higher_order_thinking":
        prompts = [
            f"[{cat_label} • {lens}] In a multi-step Class {grade} {subject} challenge combining '{cname}' with real-world constraints, what is the strongest approach?",
            f"[{cat_label} • {lens}] Suppose an experiment or calculation in '{cname}' gives an unexpected result. What should a good problem-solver do next?",
        ]
        corrects = [
            f"Decompose the challenge into prerequisite sub-steps, test each constraint, and verify the final result.",
            f"Inspect the assumptions, check for hidden variables or step errors, and re-test systematically.",
        ]
    else:
        prompts = [
            f"[{cat_label} • {lens}] When applying '{cname}' to a Class {grade} {subject} task, which step prevents the most common mistake?",
            f"[{cat_label} • {lens}] During a hands-on '{cname}' activity, what should you check before recording your final conclusion?",
            f"[{cat_label} • {lens}] Which action shows accurate application of '{cname}' in practice?",
            f"[{cat_label} • {lens}] If a problem in '{cname}' involves multiple pieces of data, how should you organize them?",
            f"[{cat_label} • {lens}] What is the smartest way to double-check your solution on a '{cname}' question?",
        ]
        corrects = [
            f"Aligning variables/units carefully and checking each step against {cname} principles.",
            f"Confirming that your observations and intermediate steps match the rules of {cname}.",
            f"Applying the {cname} method consistently while keeping track of units and conditions.",
            f"List the knowns and unknowns clearly, then apply {cname} one step at a time.",
            f"Plug your result back into the original scenario to verify it makes logical sense.",
        ]

    prompt = prompts[cat_idx % len(prompts)]
    correct_text = corrects[cat_idx % len(corrects)]

    distractor_sets = [
        (
            "Memorize only the final keyword without checking how it applies.",
            "Ignore units, conditions, or earlier foundational steps.",
            "Guess quickly based on whichever phrase looks longest.",
        ),
        (
            "Combine unrelated numbers or facts directly without checking rules.",
            "Reverse the cause-and-effect or numerator-and-denominator order.",
            "Skip verification steps to finish as fast as possible.",
        ),
        (
            "Assume every problem uses the exact same shortcut regardless of context.",
            "Change the given problem values to make an easy answer fit.",
            "Copy a pattern from an unrelated chapter without checking.",
        ),
    ]
    d1, d2, d3 = distractor_sets[(idx - 1) % len(distractor_sets)]

    # Rotate correct option position (A, B, C, D) across questions
    raw_opts = [
        (correct_text, True, None, None, f"Demonstrates sound {cat_label.lower()} ({lens}) in {cname}."),
        (d1, False, ErrorCategory.PREREQUISITE_CONCEPT_GAP, f"ERR_PREREQ_{cid.upper()[:10]}", "Skipped prerequisite verification step."),
        (d2, False, ErrorCategory.MISCONCEPTION_REPRESENTATION, f"ERR_MISCON_{cid.upper()[:10]}", "Conceptual representation or inversion error."),
        (d3, False, ErrorCategory.IMPULSIVE_GUESS, f"ERR_IMPULSE_{cid.upper()[:10]}", "Impulsive heuristic without validation."),
    ]
    shift = (idx - 1) % 4
    rotated = raw_opts[-shift:] + raw_opts[:-shift] if shift else raw_opts

    keys = ["A", "B", "C", "D"]
    options: List[QuestionOption] = []
    correct_opt_id = f"{qid}_a"
    for k_idx, (txt, is_corr, err_cat, err_code, rat) in enumerate(rotated):
        opt_id = f"{qid}_{keys[k_idx].lower()}"
        if is_corr:
            correct_opt_id = opt_id
        options.append(
            QuestionOption(
                id=opt_id,
                key=keys[k_idx],
                text=txt,
                is_correct=is_corr,
                error_category=err_cat,
                error_code=err_code,
                rationale=rat,
            )
        )

    return Question(
        id=qid,
        concept_id=cid,
        concept_name=cname,
        chapter_id=chapter_id,
        title=f"Q{idx}: {lens} ({cat_label})",
        prompt=prompt,
        text=prompt,
        options=options,
        correct_option_id=correct_opt_id,
        difficulty=difficulty,
        category=category,
        benchmark_seconds=75 if difficulty == "easy" else (110 if difficulty == "medium" else 140),
        solution_steps=[
            f"Focus lens: {lens} within {cname}.",
            f"Verify core principle: {desc[:110]}.",
            f"Correct choice: {correct_text}",
        ],
    )


def generate_diagnostic_questions(
    db: Session,
    mode: str = "chapter",
    grade: int = 6,
    subject: str = "Mathematics",
    chapter_id: Optional[str] = None,
    concept_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generates a 20-question diagnostic assessment mapped to CIG concepts & prerequisites
    following the 5/5/4/4/2 category blueprint.
    """
    resolved = _resolve_chapter_concepts(db, chapter_id, concept_id, grade, subject)
    target_concepts = resolved["target_concepts"]
    prereq_concepts = resolved["prerequisite_concepts"]

    questions: List[Question] = []
    # Include matching seed/DB questions first if relevant (e.g. Fractions)
    seed_pool: List[Question] = []
    target_ids = {c["id"] for c in target_concepts} | {c["id"] for c in prereq_concepts}

    is_fractions = (
        (chapter_id and "FRC" in chapter_id.upper())
        or (concept_id and "fraction" in concept_id.lower())
        or ("fraction" in subject.lower())
    )
    if is_fractions or not chapter_id:
        for q in QUESTIONS_DB.values():
            if not concept_id or q.concept_id in target_ids:
                seed_pool.append(q)

    # Also pull any custom teacher questions from QuestionDB matching these concepts
    db_qs = db.query(QuestionDB).filter(QuestionDB.concept_id.in_(list(target_ids))).all()
    seen_ids = {q.id for q in seed_pool}
    for dq in db_qs:
        if dq.id not in seen_ids:
            opts = [QuestionOption(**o) if isinstance(o, dict) else o for o in (dq.options or [])]
            seed_pool.append(Question(
                id=dq.id,
                concept_id=dq.concept_id,
                concept_name=dq.concept_name,
                chapter_id=dq.chapter_id or chapter_id,
                title=dq.title,
                prompt=dq.prompt,
                options=opts,
                difficulty=dq.difficulty or "medium",
                category=dq.category or "concept_application",
                benchmark_seconds=dq.benchmark_seconds or 100,
                solution_steps=dq.solution_steps or [],
            ))
            seen_ids.add(dq.id)

    # Fill the exact 20-question blueprint (5, 5, 4, 4, 2)
    q_counter = 1
    used_seed_ids = set()
    for category, count, default_diff in BLUEPRINT_COUNTS:
        pool_for_cat = prereq_concepts if category == "prerequisite_understanding" else target_concepts
        for i in range(count):
            # Try to pick a matching seed question for Fractions if unused
            picked_seed = None
            if seed_pool:
                for sq in seed_pool:
                    if sq.id not in used_seed_ids:
                        if (category == "basic_understanding" and sq.difficulty == "easy") or (
                            category != "basic_understanding"
                        ):
                            picked_seed = sq
                            used_seed_ids.add(sq.id)
                            break

            if picked_seed:
                q_copy = picked_seed.model_copy(update={"category": category})
                questions.append(q_copy)
            else:
                c_obj = pool_for_cat[(q_counter - 1) % len(pool_for_cat)]
                diff = "advanced" if (category == "higher_order_thinking" and i == count - 1) else default_diff
                questions.append(
                    _build_generated_question(
                        idx=q_counter,
                        cat_idx=i,
                        concept=c_obj,
                        category=category,
                        difficulty=diff,
                        subject=subject,
                        grade=grade,
                        chapter_id=chapter_id,
                    )
                )
            q_counter += 1

    blueprint_summary = {cat: cnt for cat, cnt, _ in BLUEPRINT_COUNTS}
    return {
        "mode": mode,
        "grade": grade,
        "subject": subject,
        "chapter_id": chapter_id,
        "concept_id": concept_id,
        "total_questions": len(questions),
        "blueprint": blueprint_summary,
        "resolved_concepts": [c["id"] for c in target_concepts],
        "resolved_prerequisites": [c["id"] for c in prereq_concepts],
        "questions": [q.model_dump() for q in questions],
    }
