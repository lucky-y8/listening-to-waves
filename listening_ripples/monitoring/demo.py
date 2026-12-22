"""Explicitly synthetic data, generated only on request, never sent to a model."""
from .schemas import Post, SOURCES

SAMPLES = (
    "海岬耳机新配色上架，大家会选哪一款？",
    "新款的降噪体验不错，在地铁上听播客很清楚。",
    "Hearing a buzz in the left ear. I requested a refund.",
    "新しいデザインが好きです。通勤には便利だと思います。",
    "客服响应太慢，三天都没解决，已经投诉了。",
    "Great battery life on my morning commute.",
    "ケースを開けた時に発火した。原因を調べてほしい。",
    "海岬发布新一代耳机，明天开放预售。",
    "价格比上一代高，音质提升值得吗？",
    "The fit is disappointing for longer runs.",
    "音質に満足しています。友人にもおすすめです。",
    "耳机和手机怎么配对？有没有详细的使用教程？",
    "充电盒起火的说法有依据吗？等待官方说明。",
    "Love the new product. The ear tips are comfortable.",
    "右耳连接故障，申请换货还在等回复。",
    "海岬的售后服务很满意，当天就换好了。",
    "How do I turn off noise cancellation?",
    "新しいケースの発売日はいつですか？",
    "这个价格能有这样的音质，值得推荐。",
    "The latest firmware update is available today.",
)


def sample_rows(now: int):
    index = 0
    for day, count in enumerate((13, 18, 9, 12, 6, 10, 5)):
        for _ in range(count):
            stamp = now - 86400 * day
            post = Post(source=SOURCES[index % 3], external_id=str(index),
                        text=SAMPLES[index % len(SAMPLES)], published_at=stamp)
            yield post, stamp
            index += 1
