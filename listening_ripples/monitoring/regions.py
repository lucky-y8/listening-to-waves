"""Coarse post metadata and literal place mentions are separate signals."""
import re
import unicodedata

# Never assign an author's location from the post text, profile or network.
REGIONS = {
    "北京": "Beijing", "天津": "Tianjin", "河北": "Hebei 石家庄 唐山 保定 雄安",
    "山西": "Shanxi 太原 大同", "内蒙古": "Inner_Mongolia 呼和浩特 包头 鄂尔多斯",
    "辽宁": "Liaoning 沈阳 大连 鞍山", "吉林": "Jilin 长春", "黑龙江": "Heilongjiang 哈尔滨 大庆",
    "上海": "Shanghai", "江苏": "Jiangsu 南京 苏州 无锡 常州 南通 徐州 扬州 昆山",
    "浙江": "Zhejiang 杭州 宁波 温州 绍兴 嘉兴 义乌 金华", "安徽": "Anhui 合肥 芜湖 黄山",
    "福建": "Fujian 福州 厦门 泉州", "江西": "Jiangxi 南昌 赣州 九江",
    "山东": "Shandong 济南 青岛 烟台 潍坊 淄博 临沂", "河南": "Henan 郑州 洛阳 开封",
    "湖北": "Hubei 武汉 宜昌 襄阳", "湖南": "Hunan 长沙 株洲 湘潭 岳阳",
    "广东": "Guangdong 广州 深圳 珠海 佛山 东莞 惠州 汕头 湛江",
    "广西": "Guangxi 南宁 桂林 柳州", "海南": "Hainan 海口 三亚", "重庆": "Chongqing",
    "四川": "Sichuan 成都 绵阳 宜宾", "贵州": "Guizhou 贵阳 遵义", "云南": "Yunnan 昆明 丽江",
    "西藏": "Tibet 拉萨", "陕西": "Shaanxi 西安 咸阳 宝鸡", "甘肃": "Gansu 兰州",
    "青海": "Qinghai 西宁", "宁夏": "Ningxia 银川", "新疆": "Xinjiang 乌鲁木齐 喀什",
    "台湾": "Taiwan 台北 台中 高雄 臺灣 臺北", "香港": "Hong_Kong", "澳门": "Macao Macau 澳門",
}
ALIASES = {alias.replace("_", " ").casefold(): region for region, names in REGIONS.items()
           for alias in [region, *names.split()]}
ENGLISH = "|".join(key for key in ALIASES if key.isascii())
CHINESE = "|".join(sorted((key for key in ALIASES if not key.isascii()), key=len, reverse=True))
PLACE = re.compile(rf"{CHINESE}|(?<![a-z])(?:{ENGLISH})(?![a-z])")
PREFIX = re.compile(r"^(?:(?:ip\s*)?(?:属地|归属地)|发布于|来自)\s*:?\s*")
SUFFIX = re.compile(r"(?:省|市|特别行政区|(?:壮族|回族|维吾尔)?自治区)$")


def normalize_region(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    value = PREFIX.sub("", unicodedata.normalize("NFKC", value).strip().casefold())
    value = re.sub(r"^(?:中国|中國)[ ·/-]*", "", value)
    label = SUFFIX.sub("", value)
    if label in ALIASES:
        return ALIASES[label]
    # Compound labels such as 广东省深圳市 or 湖北 武汉.
    first = re.split(r"省|市|自治区|[ ·/-]", value, maxsplit=1)[0]
    return ALIASES.get(first) if first in REGIONS else None


def post_region(*rows):
    for row in rows:
        for key in ("ip_location", "ipLocation", "IPLocation", "IpLocation", "ip_label",
                    "region_name", "province", "Province", "region"):
            region = normalize_region(row.get(key))
            if region:
                return region
    return None


def mentioned_places(text):
    """One entry per province, in match order. No guesses about unrecognized names."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return ",".join(dict.fromkeys(ALIASES[match[0]] for match in PLACE.finditer(normalized)))


# Stable synthetic province labels solely for the built-in sample task.
DEMO_REGIONS = (
    "广东 广东 浙江 北京 上海 广东 四川 江苏 北京 福建 广东 湖北 山东 上海 浙江 "
    "北京 陕西 广东 上海 江苏 湖南 辽宁 安徽 重庆 上海 四川 浙江 广东 北京 广西 "
    "上海 河南 广东 福建 浙江 云南 江苏 广东 湖北 北京 广东 江西 山东 浙江 上海 "
    "北京 天津 新疆 江苏 广东 上海 河北 四川 浙江 上海 广东 北京 香港 江苏 浙江 "
    "安徽 广东 北京 重庆 浙江 甘肃 贵州 北京 江苏 广东 上海 福建 山东"
).split()


def demo_region(external_id):
    if external_id.isdecimal() and len(external_id) <= 3 and int(external_id) < len(DEMO_REGIONS):
        return DEMO_REGIONS[int(external_id)]
    return None
