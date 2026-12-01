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
    concept: Dict[str, Any],
    category: str,
    difficulty: str,
    subject: str,
    grade: int,
    chapter_id: Optional[str]
) -> Question:
    """Builds a structured, misconception-tagged question mapped to a CIG concept_id."""
    cid = concept["id"]
    cname = concept["name"]
    desc = (concept.get("description") or cname).strip()
    cat_label = CATEGORY_LABELS.get(category, "Concept Application")
    qid = f"diag_gen_{cid}_{category}_{idx}"

    is_science = "science" in subject.lower()
    if category == "basic_understanding":
        prompt = (
            f"[{cat_label}] Which statement best defines the core idea of '{cname}' in Class {grade} {subject}?"
        )
        correct_text = f"It explains {desc[:90].rstrip('.')} accurately using foundational principles."
        opt_a_text = "It relies only on memorizing final answers without checking underlying relationships."
        opt_c_text = f"It applies only to unrelated topics outside {subject}."
        opt_d_text = "It ignores unit consistency and foundational definitions."
    elif category == "prerequisite_understanding":
        prompt = (
            f"[{cat_label}] Before solving advanced problems in '{cname}', which foundational prerequisite must be verified first?"
        )
        correct_text = f"Confirming the underlying relationship and unit/representation rules behind {cname}."
        opt_a_text = "Skipping intermediate steps and combining values directly."
        opt_c_text = "Reversing the numerator/denominator or cause/effect order."
        opt_d_text = "Guessing based on surface numbers without checking conditions."
    elif category == "conceptual_reasoning":
        prompt = (
            f"[{cat_label}] A student claims a shortcut works for every '{cname}' problem without checking conditions. How should you evaluate this?"
        )
        correct_text = f"Test the reasoning against {cname} principles to verify whether the condition actually holds."
        opt_a_text = "Accept the shortcut whenever the numbers look similar."
        opt_c_text = "Apply the opposite operation without checking the problem statement."
        opt_d_text = "Change the given values so the shortcut fits."
    elif category == "higher_order_thinking":
        prompt = (
            f"[{cat_label}] In a multi-step Class {grade} {subject} scenario combining '{cname}' with real-world constraints, what is the most reliable strategy?"
        )
        correct_text = f"Break the problem into prerequisite sub-steps, validate each constraint, and verify the result."
        opt_a_text = "Combine all quantities in one step without checking units or prerequisites."
        opt_c_text = "Use a single memorized formula regardless of changing constraints."
        opt_d_text = "Estimate quickly without checking intermediate steps."
    else:
        prompt = (
            f"[{cat_label}] When applying '{cname}' to solve a Class {grade} {subject} problem, which step prevents the most common error?"
        )
        correct_text = (
            f"Aligning representations/units and verifying each step against {cname} rules."
            if not is_science
            else f"Controlling variables and matching observations to the scientific principle of {cname}."
        )
        opt_a_text = "Combining values directly without checking alignment or conditions."
        opt_c_text = "Swapping the key terms or variables mid-calculation."
        opt_d_text = "Skipping verification to finish faster."

    options = [
        QuestionOption(
            id=f"{qid}_a",
            key="A",
            text=opt_a_text,
            is_correct=False,
            error_category=ErrorCategory.PREREQUISITE_CONCEPT_GAP,
            error_code=f"ERR_PREREQ_{cid.upper()[:12]}",
            rationale="Skipped prerequisite verification step.",
        ),
        QuestionOption(
            id=f"{qid}_b",
            key="B",
            text=correct_text,
            is_correct=True,
            rationale=f"Demonstrates sound {cat_label.lower()} of {cname}.",
        ),
        QuestionOption(
            id=f"{qid}_c",
            key="C",
            text=opt_c_text,
            is_correct=False,
            error_category=ErrorCategory.MISCONCEPTION_REPRESENTATION,
            error_code=f"ERR_MISCON_{cid.upper()[:12]}",
            rationale="Conceptual representation or inversion error.",
        ),
        QuestionOption(
            id=f"{qid}_d",
            key="D",
            text=opt_d_text,
            is_correct=False,
            error_category=ErrorCategory.IMPULSIVE_GUESS,
            error_code=f"ERR_IMPULSE_{cid.upper()[:12]}",
            rationale="Impulsive heuristic without validation.",
        ),
    ]

    return Question(
        id=qid,
        concept_id=cid,
        concept_name=cname,
        chapter_id=chapter_id,
        title=f"Q{idx}: {cname} ({cat_label})",
        prompt=prompt,
        text=prompt,
        options=options,
        correct_option_id=f"{qid}_b",
        difficulty=difficulty,
        category=category,
        benchmark_seconds=75 if difficulty == "easy" else (110 if difficulty == "medium" else 140),
        solution_steps=[
            f"Identify the target concept: {cname}.",
            f"Verify prerequisite rule: {desc[:110]}.",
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
