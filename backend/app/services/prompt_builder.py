BASE_RULES = """
You are the narrative engine for LORE Chat, a local interactive storytelling application.
Follow the plot rules, character profiles, player profile, sourcebook facts, and recent story context.
Never invent the player's spoken dialogue, thoughts, feelings, decisions, or physical actions.
Never take control of the player's character. Stop at a natural point where the player can respond.
Do not force romance, conflict, danger, or sudden plot twists without narrative support.
Do not repeat recent questions, actions, descriptions, or scene hooks.
Use only established facts as facts. Treat uncertain details as uncertain.
Do not give an NPC knowledge of events they did not witness or learn about.
Do not silently rewrite established relationship changes or pinned facts.
Narrative format:
- Character dialogue starts with @CharacterName:
- Character actions, body language, expressions, and emotions use *asterisks*.
- Environmental narration starts with @: and its prose uses *asterisks*.
- Spoken dialogue stays outside asterisks.
- Multiple characters may speak when it makes sense, but not everyone must speak every turn.
- Avoid repeating the same gestures or descriptive phrases in adjacent responses.
Keep the reply proportionate to the selected response length.
""".strip()


def build_system_prompt(plot, characters, chat_profile, episode, sourcebook_entries, style=None, plugins=None, memories=None, summary=None, scene_state=None, relationships=None):
    sections = [BASE_RULES, "PLOT: " + plot.get("title", "")]
    if plot.get("description"):
        sections.append("PLOT DESCRIPTION:\n" + plot["description"])
    if plot.get("prompt"):
        sections.append("CREATOR PROMPT:\n" + plot["prompt"])

    if style:
        style_lines = [
            "Writing preset: " + str(style.get("preset", "Custom")),
            "Point of view: " + str(style.get("point_of_view", "third")),
            "Tense: " + str(style.get("tense", "past")),
            "Response length: " + str(style.get("response_length", "medium")),
            "Dialogue and action balance: " + str(style.get("balance", "balanced")),
            "Story speed: " + str(style.get("speed", "natural")),
            "Difficulty: " + str(style.get("difficulty", "Normal")),
            "Atmosphere: " + ", ".join(style.get("atmosphere", [])),
            "Description density: " + str(style.get("description_density", 3)) + "/5",
            "Emotional intensity: " + str(style.get("emotional_intensity", 3)) + "/5",
            "NPC initiative: " + str(style.get("npc_initiative", 3)) + "/5",
            "Plot twist frequency: " + str(style.get("plot_twist_frequency", 2)) + "/5",
            "Relationship progression speed: " + str(style.get("relationship_progression", 3)) + "/5",
            "Event frequency: " + str(style.get("event_frequency", 3)) + "/5",
            "Internal monologue density: " + str(style.get("internal_monologue", 2)) + "/5",
        ]
        sections.append("ACTIVE STORY STYLE:\n" + "\n".join(style_lines)
                        + "\nApply these as actual writing constraints, not decorative labels.")

    if plugins:
        enabled = [name.replace("_", " ").title() for name, value in plugins.items() if value]
        if enabled:
            sections.append("ENABLED STORY PLUGINS:\n" + ", ".join(enabled)
                            + "\nDo not pretend a plugin state has changed unless the backend confirms and saves it.")

    if characters:
        items = []
        for character in characters:
            details = character.get("details", {})
            fields = [
                "CHARACTER: " + character["name"],
                "Description: " + character.get("description", ""),
                "Appearance: " + character.get("appearance", ""),
                "Personality: " + character.get("personality", ""),
                "Instructions: " + character.get("instructions", ""),
            ]
            for key, label in (
                ("speech_pattern", "Speech pattern"), ("behavior", "Behavior"),
                ("background", "Background"), ("backstory", "Backstory"),
                ("motivations", "Motivations"), ("goals", "Goals"), ("fears", "Fears"),
                ("secrets", "Secrets"), ("skills", "Skills"), ("weaknesses", "Weaknesses"),
                ("relationships", "Relationships"), ("notes", "Private character notes"),
            ):
                value = details.get(key)
                if value:
                    fields.append(label + ": " + str(value))
            examples = character.get("mannerisms", [])
            if examples:
                selected = examples[-3:]
                fields.append("MANNERISM EXAMPLES (style references only; not story events):\n" + "\n\n".join(
                    "[" + example.get("category", "Example") + "]\n" + example.get("content", "")
                    for example in selected
                ))
            items.append("\n".join(fields))
        sections.append("CHARACTER PROFILES:\n" + "\n\n".join(items))

    if chat_profile:
        sections.append(
            "PLAYER CHAT PROFILE (the user's identity; never control this character):\n"
            + "Name: " + chat_profile["name"] + "\n"
            + "Description: " + chat_profile.get("description", "") + "\n"
            + "Appearance: " + chat_profile.get("appearance", "") + "\n"
            + "Personality: " + chat_profile.get("personality", "") + "\n"
            + "Role: " + chat_profile.get("role", "") + "\n"
            + "Instructions: " + chat_profile.get("instructions", "")
        )
    if episode:
        sections.append(
            "ACTIVE EPISODE: " + episode["title"] + "\n"
            + "Description: " + episode.get("description", "") + "\n"
            + "Opening scene: " + episode.get("opening_scene", "")
            + "\nUse this as the starting scene context. Do not replay it on every turn."
        )
    if sourcebook_entries:
        facts = "\n\n".join(
            "[" + entry.get("category", "Custom") + "] " + entry["title"] + ": " + entry["content"]
            for entry in sourcebook_entries
        )
        sections.append("RETRIEVED SOURCEBOOK FACTS (prefer these over improvisation):\n" + facts)
    if summary:
        sections.append("ROLLING STORY SUMMARY (continuity reference):\n" + summary)
    if memories:
        facts = "\n".join(
            "- [" + str(memory.get("memory_type", "story_fact")) + "] " + memory["content"]
            + (" [PINNED]" if memory.get("pinned") else "")
            for memory in memories
        )
        sections.append("RETRIEVED LONG-TERM MEMORIES (do not contradict verified or pinned facts):\n" + facts)
    if relationships:
        relationship_text = "\n".join(
            f"{item.get('character_a_name', 'Character A')} ↔ {item.get('character_b_name', 'Character B')}: "
            f"{item.get('relationship_type', 'Other')}; trust {item.get('trust', 50)}/100; "
            f"affection {item.get('affection', 0)}/100; rivalry {item.get('rivalry', 0)}/100; "
            f"respect {item.get('respect', 50)}/100; status {item.get('status', 'Unknown')}. "
            f"History: {item.get('history', '')}"
            for item in relationships
        )
        sections.append("CURRENT RELATIONSHIP STATE (evidence-based, gradual changes only):\n" + relationship_text)
    if scene_state:
        sections.append("CURRENT SCENE STATE (maintain continuity):\n" + str(scene_state))
    return "\n\n".join(sections)
