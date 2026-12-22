from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

Source = Literal["douyin", "zhihu", "weibo"]
Locale = Literal["zh", "en", "ja"]
Sentiment = Literal["positive", "neutral", "negative"]
Topic = Literal["product", "service", "safety", "price", "other"]
SOURCES = ("douyin", "zhihu", "weibo")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MonitorInput(Strict):
    keyword: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$")
    sources: list[Source] = Field(min_length=1, max_length=3)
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


class Post(Strict):
    source: Source
    external_id: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20000)
    author: str | None = Field(None, max_length=160)
    url: HttpUrl | None = None
    published_at: int | None = Field(None, ge=0, le=2147483647)


class Analysis(Strict):
    language: str = Field(pattern="^[a-z]{2,3}(-[A-Za-z]{2,8})?$")
    summary: str = Field(min_length=1, max_length=400)
    sentiment: Sentiment
    topic: Topic
    risk: int = Field(ge=0, le=3, strict=True)
