from pydantic import BaseModel, Field


class PlotCreate(BaseModel):
    title: str = Field(min_length=1, max_length=45)
    description: str = Field(default="", max_length=5000)
    prompt: str = Field(default="", max_length=5400)


class CharacterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=25)
    description: str = ""
    appearance: str = ""
    personality: str = ""
    instructions: str = ""


class ChatProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    description: str = ""
    appearance: str = ""
    personality: str = ""
    role: str = ""
    instructions: str = ""


class EpisodeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    opening_scene: str = Field(default="", max_length=3300)
    is_default: bool = False


class SourcebookCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = ""


class SourcebookEntryCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    keywords: list[str] = Field(default_factory=list, max_length=5)
    content: str = Field(min_length=1)
    category: str = "Custom"
    priority: int = Field(default=50, ge=0, le=100)
    enabled: bool = True
    always_active: bool = False
    case_sensitive: bool = False
    whole_word: bool = False


class ChatCreate(BaseModel):
    episode_id: str | None = None
    chat_profile_id: str | None = None
    title: str = Field(default="New Story", max_length=100)
    model: str = ""


class UserMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    model: str = ""
