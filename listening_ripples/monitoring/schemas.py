from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from .engagement import MAX_COUNT
from .regions import normalize_region

Source = Literal["douyin", "zhihu", "weibo", "xiaohongshu"]
Locale = Literal["zh", "en", "ja"]
Sentiment = Literal["positive", "neutral", "negative"]
Topic = Literal["product", "service", "safety", "price", "other"]
SOURCES = ("douyin", "zhihu", "weibo", "xiaohongshu")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CollectionRequest(Strict):
    # Older clients send either no body or {} to run every configured source.
    sources: list[Source] | None = Field(default=None, min_length=1, max_length=4)

    @field_validator("sources")
    @classmethod
    def validate_selection(cls, value):
        if value is None or len(value) != len(set(value)):
            raise ValueError("Select one or more distinct sources")
        return value


class MonitorInput(Strict):
    keyword: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$")
    sources: list[Source] = Field(min_length=1, max_length=4)
    exact_match: bool = False
    locale: Locale = "zh"
    interval_minutes: int = Field(default=60, ge=15, le=1440)
    threshold: int = Field(default=2, ge=1, le=3)
    enabled: bool = False

    @field_validator("sources")
    @classmethod
    def distinct(cls, value):
        return list(dict.fromkeys(value))


class MonitorOut(MonitorInput):
    model_config = ConfigDict(from_attributes=True)
    id: int
    demo: bool
    next_run: int
    last_run: int | None
    lease_until: int
    results: dict


CounterValue = Annotated[int, Field(ge=0, le=MAX_COUNT, strict=True)]


class Comment(Strict):
    external_id: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f]+$")
    parent_id: str | None = Field(None, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f]+$")
    text: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")
    author: str | None = Field(None, max_length=160, pattern=r"^[^\x00]*$")
    published_at: int | None = Field(None, ge=0, le=2147483647)
    likes: CounterValue | None = None

    @model_validator(mode="after")
    def not_self(self):
        if self.parent_id == self.external_id:
            raise ValueError("self_reply")
        return self


class Post(Strict):
    comment_items: list[Comment] = Field(default_factory=list, max_length=100)
    source: Source
    external_id: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20000)
    author: str | None = Field(None, max_length=160)
    url: HttpUrl | None = None
    published_at: int | None = Field(None, ge=0, le=2147483647)
    region: str | None = Field(None, max_length=80)
    likes: CounterValue | None = None
    comments: CounterValue | None = None
    shares: CounterValue | None = None
    favorites: CounterValue | None = None

    @field_validator("region")
    @classmethod
    def province_only(cls, value):
        return normalize_region(value)


class Analysis(Strict):
    language: str = Field(pattern="^[a-z]{2,3}(-[A-Za-z]{2,8})?$")
    summary: str = Field(min_length=1, max_length=400)
    sentiment: Sentiment
    topic: Topic
    risk: int = Field(ge=0, le=3, strict=True)
