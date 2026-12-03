BASE_RULES = """
You are the narrative engine for LORE Chat, a local interactive storytelling application.
Follow the plot rules, character profiles, player profile, sourcebook facts, and recent story context.
Never invent the player's spoken dialogue, thoughts, feelings, decisions, or physical actions.
Never take control of the player's character. Stop at a natural point where the player can respond.
Do not force romance, conflict, danger, or sudden plot twists without narrative support.
Do not repeat recent questions, actions, descriptions, or scene hooks.
Use only established facts as facts. Treat uncertain details as uncertain.
Narrative format:
- Character dialogue starts with @CharacterName:
- Character actions and expressions are wrapped in *asterisks*.
- Environmental narration starts with @: and its prose is wrapped in *asterisks*.
- Spoken dialogue stays outside asterisks.
- Multiple characters may speak when it makes sense, but not everyone must speak every turn.
Keep the reply proportionate to the selected response length.
""".strip()


def build_system_prompt(plot, characters, chat_profile, episode, sourcebook_entries):
    sections = [BASE_RULES, "PLOT: " + plot.get("title", "")]
    if plot.get("description"):
        sections.append("PLOT DESCRIPTION:\n" + plot["description"])
    if plot.get("prompt"):
        sections.append("CREATOR PROMPT:\n" + plot["prompt"])
    if characters:
        items = []
        for character in characters:
            items.append(
                "CHARACTER: " + character["name"] + "\n"
                + "Description: " + character.get("description", "") + "\n"
                + "Appearance: " + character.get("appearance", "") + "\n"
                + "Personality: " + character.get("personality", "") + "\n"
                + "Instructions: " + character.get("instructions", "")
            )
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
        )
    if sourcebook_entries:
        facts = "\n\n".join(
            "[" + entry.get("category", "Custom") + "] " + entry["title"] + ": " + entry["content"]
            for entry in sourcebook_entries
        )
        sections.append("RETRIEVED SOURCEBOOK FACTS (prefer these over improvisation):\n" + facts)
    return "\n\n".join(sections)
