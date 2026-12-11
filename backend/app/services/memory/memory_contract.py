# app/services/memory/memory_contract.py
"""
Memory Contract - Defines allowed domains and keys for UserMemoryFact storage.

This contract ensures consistency and prevents invalid data from being stored.
"""

from typing import Any, Dict, List, Optional

# Allowed domains for memory facts
ALLOWED_DOMAINS = {
    "lifestyle": "Lifestyle patterns (sleep, hydration, activity, etc.)",
    "medical": "Medical information (conditions, medications, allergies)",
    "preferences": "User preferences (communication style, interests)",
    "routines": "Daily and weekly routines",
    "goals": "Health and fitness goals",
    "vitals": "Vital signs data from devices (heart_rate_bpm, etc.)",
    # Stage 06 / B1: user-stated body-function status that tailors plans (non-diagnostic, I6-canonical).
    "function": "User-stated body-function status (swallowing, mobility, breathing, ...)",
    # Stage 06 / B1.5-a: friendly plan-intake answers (goal, allergies, preferences, budget, time).
    "intake": "User-stated plan-intake answers (goal, allergies, food/exercise preferences, budget, time)",
    # CR-01 longitudinal user-understanding domains (non-medical; I6-canonical).
    "work": "Work context (occupation, schedule, stressors)",
    "education": "Education background (level, field of study)",
    "social": "Social context (household, support, relationships, activity preference)",
    "values": "Personal values and life priorities",
    "barriers": "Practical barriers (time, financial, environmental, motivation)",
}

# Allowed keys per domain
ALLOWED_KEYS: Dict[str, List[str]] = {
    "lifestyle": [
        "sleep_duration_hours",
        "sleep_quality",
        "hydration_ml",
        "activity_level",
        "steps_count",
        "exercise_minutes",
        "mood",
        "stress_level",
        "food_habits",
        "diet_notes",
        # R-149: what the programme interview learned, as ONE readable sentence in the user's language (chat reads it as ordinary I6 memory).
        "training_profile",
        "nutrition_profile",
        # R-163: «do you take a protein supplement?» - asked once by the meal interview, then used by every module (Codex P2: the contract must allow it).
        "protein_supplement",
    ],
    "medical": [
        "conditions",
        "medications",
        "allergies",
        "health_concerns",
        # R-109: short user-stated episode notes (onset, triggers, previous episodes, what was done, suspected cause).
        "symptom_episodes",
        # R-014: user-stated family health history (never inferred; only what the user said).
        "family_history",
        # R-074 step 4: what the user's own CONFIRMED documents say (lab values, prescribed medicines).
        "lab_results",
        "prescribed_medications",
        "imaging_reports",  # R-171 D1: imaging report type + date + the conclusion as printed
        "medicines_shown",  # R-172: medicine packs the user photographed (name, generic, printed strength / form, date)
        "medicine_sources",  # R-174: the pages behind a medicine answer (kept, shown only on «how do you know?»); machine state, never sent to the model
        "medicine_use",  # R-172 B: what the user does with a medicine he showed (take / ill / outcome), one line each, his own answers
        "episode_log",  # R-178: dated episodes (symptom told with a medicine pack / lab value outside its range) - machine state for early-detection signals; the readable line goes to symptom_episodes
        "pain_log",  # R-171 P3a: dated pain scores 0-10 per body region («knee 2026-12-10 6»), the user's own numbers
        "screening_history",  # R-171 W1: when the user last had mammography / pap smear / bone density (her own words, year only)
        # R-153: verification status of each stated condition (stated / doctor_confirmed / document_supported) - vocabulary only.
        "condition_verification",
    ],
    "preferences": [
        "communication_style",
        "notification_preferences",
        "service_preferences",  # R-124: {field: {slot: text}} - pool / gym / salon … what the user told Sedi (care_journey.preferences)
        "language_preference",
        "interests",
        "timezone",
        "quiet_hours",
        # CR-01 interaction preferences (non-diagnostic).
        "response_length",
        "interaction_style",
        "follow_up_preference",
        "listen_before_advice",
        "proactive_checkin_preference",
        # Pilot V1 screen 6: per-plan reminder days / lead and the weekly-review day (JSON per domain).
        "plan_settings",
        # R-184 am.3: «Sedi replies with voice» switch of the chat box (JSON {"reply_with_voice": bool}; machine setting, default OFF).
        "voice_reply",
        # R-133: the user's daily-energy goal (lose / maintain / gain), the pregnancy answer and the eating-disorder signal (JSON; machine setting).
        "energy_profile",
        # R-145..R-148: the durable exercise / nutrition programmes Sedi prepares with the user (JSON; chat reads a compact summary line, not the blob).
        "programmes",
        # R-149: the open programme interview (draft answers + the question Sedi is waiting for); machine state, never shown to the model.
        "programme_draft",
        "medicine_draft",  # R-172 B: the open «why this pack?» / take / ill question (machine state, 24 h)
        "pain_draft",  # R-171 P3a: the open «how strong is it now, 0-10?» question (machine state, 24 h)
        "womens_care_draft",  # R-171 W1: the open women's-care question (screening dates / reminder offer); machine state, 24 h
        "symptom_draft",  # R-153 2c: the open symptom-interview state (machine state, 24 h)
    ],
    "intake": [
        "goal",
        "allergies",
        "food_preferences",
        "budget",
        "cooking_time",
        "meal_times",
        "exercise_preferences",
        "exercise_time",
        "equipment",
    ],
    "function": [
        "swallowing",
        "mobility",
        "breathing",
        "balance",
        "cognition",
        "senses",
        "pain_fatigue",
        "digestion",
        "glucose",
        "appetite",
        "general",
    ],
    "routines": [
        "wake_time",
        "bedtime",
        "meal_times",
        "exercise_schedule",
    ],
    "goals": [
        "health_path",  # R-126 P2: the user's own destination sentence of «مسیر سلامت» (i8/today.py)
        "health_goals",
        "fitness_goals",
        "lifestyle_goals",
    ],
    "vitals": [
        "heart_rate_bpm",
        "blood_pressure_sys",
        "blood_pressure_dia",
        "glucose_mg_dl",
        "temperature_c",
    ],
    "work": [
        "occupation",
        "work_schedule",
        "work_stressors",
    ],
    "education": [
        "education_level",
        "field_of_study",
    ],
    "social": [
        "household_context",
        "home_city",  # J1 (R-094/R-093): where the user lives, stated in conversation - memory only, no profile field
        "home_area",  # neighbourhood / district («تهران‌پارس», «منطقه 8»)
        "places",  # R-130: the user's precise home / work point (consent-gated; renders as a label only; i6/user_places.py)
        "support_network",
        "important_relationships",
        "social_activity_preference",
    ],
    "values": [
        "important_values",
        "life_priorities",
    ],
    "barriers": [
        "time_constraints",
        "financial_constraints",
        "environmental_constraints",
        "motivation_barriers",
    ],
}


# v636 ownership classes. I6 may store a key only when it is CANONICAL_I6 or
# explicitly LEGACY_COMPATIBILITY (non-authoritative). Stronger owners win.
CANONICAL_I6 = "CANONICAL_I6"
CANONICAL_PROFILE = "CANONICAL_PROFILE"
CANONICAL_HEALTH = "CANONICAL_HEALTH"
CANONICAL_MEDICATION = "CANONICAL_MEDICATION"
CANONICAL_GOALS_OR_LIFESTYLE = "CANONICAL_GOALS_OR_LIFESTYLE"
CANONICAL_VITALS_I9 = "CANONICAL_VITALS_I9"
LEGACY_COMPATIBILITY = "LEGACY_COMPATIBILITY"

# Read-only aliases: never persist the left-hand key as a second truth.
LEGACY_KEY_ALIASES: Dict[tuple, tuple] = {
    ("preferences", "language"): ("preferences", "language_preference"),
}

# Keys that must not be written as independent I6 truth (stronger owner exists).
I6_WRITE_BLOCKED_OWNERS = frozenset({
    CANONICAL_PROFILE,
    CANONICAL_HEALTH,
    CANONICAL_MEDICATION,
    CANONICAL_VITALS_I9,
})

KEY_OWNERSHIP_OVERRIDES: Dict[tuple, str] = {
    ("preferences", "timezone"): CANONICAL_PROFILE,  # UserProfileCore.timezone
    ("preferences", "quiet_hours"): CANONICAL_PROFILE,  # NotificationPrefs + UserProfileCore quiet window
    ("medical", "conditions"): CANONICAL_HEALTH,  # UserCondition
    ("medical", "medications"): CANONICAL_MEDICATION,  # UserMedication
    ("medical", "allergies"): LEGACY_COMPATIBILITY,  # UserProfileFact.allergy is structured owner; no dedicated table
    ("medical", "health_concerns"): CANONICAL_I6,
    ("medical", "symptom_episodes"): CANONICAL_I6,
    ("medical", "family_history"): CANONICAL_I6,
    ("medical", "lab_results"): CANONICAL_I6,
    ("medical", "prescribed_medications"): CANONICAL_I6,
    ("medical", "imaging_reports"): CANONICAL_I6,
    ("medical", "screening_history"): CANONICAL_I6,
    ("medical", "pain_log"): CANONICAL_I6,
    ("medical", "episode_log"): CANONICAL_I6,
    ("medical", "medicines_shown"): CANONICAL_I6,
    ("medical", "medicine_use"): CANONICAL_I6,
    ("medical", "medicine_sources"): CANONICAL_I6,
    ("medical", "condition_verification"): CANONICAL_I6,
}

# R-014 "second memory": user-STATED health facts that Sedi may use when answering (consent-gated reads).
# The generic I6 projection still excludes the medical domain (conditions/medications come from their own
# owners); these two keys are projected through HealthContextAdapter only.
I6_USER_STATED_HEALTH_KEYS = (
    ("medical", "health_concerns"),
    ("medical", "symptom_episodes"),
    ("medical", "family_history"),
    ("medical", "lab_results"),
    ("medical", "prescribed_medications"),
    ("medical", "imaging_reports"),
    ("medical", "screening_history"),
    ("medical", "pain_log"),
    ("medical", "medicines_shown"),
    ("medical", "medicine_use"),
)

DOMAIN_OWNERSHIP_DEFAULT: Dict[str, str] = {
    "lifestyle": CANONICAL_I6,
    "routines": CANONICAL_I6,
    "preferences": CANONICAL_I6,
    "work": CANONICAL_I6,
    "education": CANONICAL_I6,
    "social": CANONICAL_I6,
    "values": CANONICAL_I6,
    "barriers": CANONICAL_I6,
    "goals": CANONICAL_GOALS_OR_LIFESTYLE,  # UserGoal is product owner; I6 goals are compatibility-only
    "medical": CANONICAL_HEALTH,
    "vitals": CANONICAL_VITALS_I9,
}

# I6 facts that may be projected into Sedi/LLM context as I6 memory (not as a competing owner).
I6_CONTEXT_EXCLUDED_KEYS = frozenset({
    ("preferences", "timezone"),
    ("preferences", "quiet_hours"),
    ("preferences", "language_preference"),
    ("preferences", "plan_settings"),  # machine settings (reminder days / review day), not something to tell the model
    ("preferences", "voice_reply"),  # R-184 am.3: the app's voice-reply switch (machine setting)
    ("preferences", "energy_profile"),  # machine setting of the daily-energy guard (R-133), not something to tell the model
    ("preferences", "programmes"),  # R-145: the structured programme blob; chat gets programmes.summary_lines instead
    ("preferences", "programme_draft"),  # R-149: the open interview state (machine state)
    ("preferences", "symptom_draft"),  # R-153 2c: the open symptom-interview state (machine state)
    ("medical", "medicine_sources"),  # R-174: pages only for the «how do you know?» answer
    ("medical", "episode_log"),  # R-178: machine JSON of the episodes; the model gets the readable symptom_episodes lines
    ("preferences", "medicine_draft"),  # R-172 B (Codex P2, PR 290): the open medicine-purpose state - reason / pending answer, never sent to the model
    ("preferences", "pain_draft"),  # same class (R-065): the open pain question
    ("preferences", "womens_care_draft"),  # same class (R-065): the open women's-care question
})
I6_CONTEXT_EXCLUDED_DOMAINS = frozenset({"medical", "vitals", "goals"})


def render_stated_value(raw: Any) -> str:
    """JSON memory value -> short readable text («دیابت، فشار خون»)."""
    import json as _json

    if raw is None:
        return ""
    try:
        data = _json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        data = raw
    if isinstance(data, (list, tuple)):
        return "، ".join(str(x).strip() for x in data if str(x).strip())
    if isinstance(data, dict) and "value" in data:
        return str(data["value"]).strip()
    return str(data).strip()


class MemoryContract:
    """Validates memory fact domains and keys"""
    
    @staticmethod
    def is_valid_domain(domain: str) -> bool:
        """Check if domain is allowed"""
        return domain in ALLOWED_DOMAINS
    
    @staticmethod
    def is_valid_key(domain: str, key: str) -> bool:
        """Check if key is allowed for the given domain"""
        if domain not in ALLOWED_KEYS:
            return False
        return key in ALLOWED_KEYS[domain]

    @staticmethod
    def canonicalize_key(domain: str, key: str) -> tuple:
        """Map a legacy reader/writer key onto the single canonical vocabulary pair."""
        return LEGACY_KEY_ALIASES.get((domain, key), (domain, key))

    @staticmethod
    def classify_ownership(domain: str, key: str) -> str:
        canonical_domain, canonical_key = MemoryContract.canonicalize_key(domain, key)
        override = KEY_OWNERSHIP_OVERRIDES.get((canonical_domain, canonical_key))
        if override:
            return override
        return DOMAIN_OWNERSHIP_DEFAULT.get(canonical_domain, CANONICAL_I6)

    @staticmethod
    def i6_write_permitted(domain: str, key: str) -> tuple:
        """
        Whether I6 may persist this key as a writable fact.

        Compatibility/cache keys with a stronger owner are rejected so I6 cannot
        become a second canonical truth store.
        """
        owner = MemoryContract.classify_ownership(domain, key)
        if owner in I6_WRITE_BLOCKED_OWNERS:
            return False, (
                f"NON_I6_CANONICAL_OWNER:{owner} for {domain}/{key}. "
                "I6 cannot store a competing truth for this concept."
            )
        return True, None

    @staticmethod
    def is_i6_context_projectable(domain: str, key: str) -> bool:
        canonical_domain, canonical_key = MemoryContract.canonicalize_key(domain, key)
        if canonical_domain in I6_CONTEXT_EXCLUDED_DOMAINS:
            return False
        if (canonical_domain, canonical_key) in I6_CONTEXT_EXCLUDED_KEYS:
            return False
        return MemoryContract.classify_ownership(canonical_domain, canonical_key) in {
            CANONICAL_I6,
            LEGACY_COMPATIBILITY,
        }
    
    @staticmethod
    def validate_fact(domain: str, key: str) -> tuple:
        """
        Validate a memory fact.
        
        Returns:
            (is_valid, error_message)
        """
        domain, key = MemoryContract.canonicalize_key(domain, key)
        if not MemoryContract.is_valid_domain(domain):
            return False, f"Invalid domain: {domain}. Allowed: {list(ALLOWED_DOMAINS.keys())}"
        
        if not MemoryContract.is_valid_key(domain, key):
            return False, f"Invalid key '{key}' for domain '{domain}'. Allowed: {ALLOWED_KEYS.get(domain, [])}"

        permitted, owner_err = MemoryContract.i6_write_permitted(domain, key)
        if not permitted:
            return False, owner_err
        
        return True, None
    
    @staticmethod
    def get_allowed_keys_for_domain(domain: str) -> List[str]:
        """Get all allowed keys for a domain"""
        return ALLOWED_KEYS.get(domain, [])
