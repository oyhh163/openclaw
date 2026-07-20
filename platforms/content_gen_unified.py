"""
统一内容生产脚本 —— 读取文案编辑规则，按平台调用 LLM 生成
用法: python3 platforms/content_gen_unified.py --platform xiaohongshu|pengyouquan|douyin|gongzhonghao
"""
import json, os, sys, re, datetime, argparse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
OUTPUT_BASE = os.path.expanduser("~/Desktop/销售话术")
RULES_PATH = os.path.join(OUTPUT_BASE, WORKSPACE, "文案编辑规则-v2.3.md")

# DeepSeek（可选）
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = "deepseek-chat"

# MiniMax 文本模型（OpenAI 兼容；国内默认 api.minimaxi.com，海外用 api.minimax.io）
MINIMAX_API_KEY = os.environ.get("MINIMAX_API_KEY", "")
MINIMAX_BASE_URL = "https://api.minimaxi.com/v1"
MINIMAX_MODEL = "MiniMax-M3"


def _read_secret(name: str, default: str = "") -> str:
    try:
        from openclaw_secrets import get as secret_get

        value = secret_get(name, default=None)
        if value not in (None, ""):
            return str(value)
    except (ImportError, OSError, ValueError):
        pass
    return str(os.environ.get(name, default) or default)


def resolve_llm_config() -> dict[str, str]:
    """解析 LLM 配置。优先 MiniMax（MINIMAX_API_KEY），否则 DeepSeek。"""
    provider = _read_secret("OPENCLAW_LLM_PROVIDER", "").strip().lower()
    minimax_key = _read_secret("MINIMAX_API_KEY", MINIMAX_API_KEY)
    deepseek_key = _read_secret("DEEPSEEK_API_KEY", DEEPSEEK_API_KEY)

    use_minimax = provider == "minimax" or (provider != "deepseek" and minimax_key)
    if use_minimax:
        base = _read_secret("MINIMAX_BASE_URL", MINIMAX_BASE_URL).rstrip("/")
        api_url = _read_secret("MINIMAX_API_URL", f"{base}/chat/completions")
        return {
            "provider": "minimax",
            "api_key": minimax_key,
            "api_url": api_url,
            "model": _read_secret("MINIMAX_MODEL", MINIMAX_MODEL),
        }

    return {
        "provider": "deepseek",
        "api_key": deepseek_key,
        "api_url": _read_secret("DEEPSEEK_API_URL", DEEPSEEK_URL),
        "model": _read_secret("DEEPSEEK_MODEL", DEEPSEEK_MODEL),
    }


def resolve_deepseek_config():
    """兼容旧调用方：返回 api_key / api_url / model（实际可能是 MiniMax）。"""
    cfg = resolve_llm_config()
    return {
        "api_key": cfg["api_key"],
        "api_url": cfg["api_url"],
        "model": cfg["model"],
        "provider": cfg.get("provider", "deepseek"),
    }

# 平台信息
PLATFORMS = {
    "xiaohongshu":  {"label": "小红书", "file": "小红书.md", "max_words": 350, "desc": "小红书平台·分享生活/攻略"},
    "pengyouquan":  {"label": "朋友圈", "file": "朋友圈.md", "max_words": 150, "desc": "微信朋友圈·真实生活分享"},
    "douyin":       {"label": "抖音",   "file": "抖音.md",   "max_words": 300, "desc": "抖音·口播短视频"},
    "gongzhonghao": {"label": "公众号", "file": "公众号.md", "max_words": 2000,"desc": "微信公众号·深度长文"},
}

def load_rules():
    path = os.path.join(WORKSPACE, "文案编辑规则-v2.3.md")
    if not os.path.isfile(path):
        print(f"[ERROR] 规则文件不存在: {path}")
        return ""
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()

def extract_section(rules_text, section_title):
    """从规则文档中提取指定章节（支持标题中含特殊字符）"""
    lines = rules_text.split('\n')
    result = []
    in_section = False
    section_depth = None
    for line in lines:
        stripped = line.strip()
        # 匹配标题行，section_title 可能含在标题中（后面可能有emoji等）
        if re.match(r'^#{1,5}\s', stripped):
            # 去掉 # 和开头空格，看内容是否包含 section_title
            content_after_hash = re.sub(r'^#+\s*', '', stripped)
            if section_title in content_after_hash:
                in_section = True
                section_depth = line.count('#')
                result.append(line)
                continue
        if in_section:
            if re.match(r'^#{1,5}\s', stripped):
                cur_depth = line.count('#')
                if cur_depth <= section_depth:
                    break
            result.append(line)
    return '\n'.join(result).strip()

def call_llm(prompt, max_tokens=4096, *, system_prompt=None, temperature=0.65):
    """调用 LLM（MiniMax 或 DeepSeek，OpenAI Chat Completions 兼容）。"""
    cfg = resolve_llm_config()
    if not cfg["api_key"]:
        provider = cfg.get("provider", "llm")
        key_name = "MINIMAX_API_KEY" if provider == "minimax" else "DEEPSEEK_API_KEY"
        print(f"[ERROR] {key_name} 未设置")
        return ""
    
    import requests
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": cfg["model"],
        "messages": [
            {
                "role": "system",
                "content": system_prompt or "你是专业的内容运营助手。严格遵守事实、平台和输出格式要求。"
            },
            {"role": "user", "content": prompt}
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False
    }
    if cfg.get("provider") == "minimax":
        # MiniMax-M3 默认会输出长思考链，导致 JSON 被截断；结构化生成需关闭
        payload["thinking"] = {"type": "disabled"}
    try:
        resp = requests.post(cfg["api_url"], json=payload, headers=headers, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        if "choices" in data and len(data["choices"]) > 0:
            return data["choices"][0]["message"]["content"]
        else:
            print(f"[ERROR] API 返回异常: {data}")
            return ""
    except Exception as e:
        print(f"[ERROR] LLM 调用失败: {e}")
        return ""


def call_llm_for_json(prompt, max_tokens=8192):
    """高质量内容包等结构化输出：低温 + 关闭 thinking + 强制 JSON。"""
    return call_llm(
        prompt,
        max_tokens,
        system_prompt=(
            "你是结构化 JSON 生成器。只输出一个合法 JSON 对象，"
            "不要 markdown 代码块，不要解释，不要输出思考过程。"
        ),
        temperature=0.35,
    )

def _generate_douyin_quality(*, project_path=None, vocab_id=None, output_base=None):
    """执行抖音高质量脚本生成，并写出兼容 Markdown + 结构化 JSON。"""
    from centers.content_quality.pipeline import (
        DouyinQualityPipeline,
        default_vocab_id,
        generation_output_dir,
        load_project_file,
        project_from_vocab,
    )

    project = (
        load_project_file(project_path)
        if project_path
        else project_from_vocab(vocab_id or default_vocab_id())
    )
    pipeline = DouyinQualityPipeline(call_llm, max_rewrites=2)
    print(f"[content_gen] 高质量模式 vocab={project.vocab_id} product={project.product_name}")
    package = pipeline.generate(project)
    output_dir = generation_output_dir(output_base)
    paths = pipeline.write_outputs(package, output_dir)
    if os.environ.get("OPENCLAW_RENDER_MEDIA", "1") not in ("0", "false", "False"):
        from centers.content_quality.media_producer import persist_package, render_package_media

        media = render_package_media(package, output_dir, mode=os.environ.get("OPENCLAW_MEDIA_MODE", "auto"))
        package = media.get("package") or package
        persist_package(package, paths["json"])
    print(
        "[content_gen] ✅ 抖音高质量发布包已保存 "
        f"(状态={package['status']}, 变体={len(package['variants'])})"
    )
    print(f"[content_gen]   Markdown: {paths['markdown']}")
    print(f"[content_gen]   JSON: {paths['json']}")
    return package["quality_summary"]["passed_variants"] > 0


def generate_all(platform, *, project_path=None, vocab_id=None, output_base=None):
    """生成该平台的所有内容"""
    if platform not in PLATFORMS:
        print(f"[ERROR] 未知平台: {platform}")
        return False

    if platform == "douyin":
        try:
            return _generate_douyin_quality(
                project_path=project_path,
                vocab_id=vocab_id,
                output_base=output_base,
            )
        except Exception as e:
            print(f"[ERROR] 抖音高质量内容生成失败: {e}")
            return False
    
    pinfo = PLATFORMS[platform]
    rules = load_rules()
    if not rules:
        return False
    
    today = datetime.datetime.now()
    date_dir = today.strftime("%Y-%m-%d")
    output_dir = os.path.join(OUTPUT_BASE, date_dir)
    os.makedirs(output_dir, exist_ok=True)
    
    # 提取各平台规则
    plat_name = pinfo["label"]
    max_words = pinfo["max_words"]
    
    # 生成主文案
    print(f"[content_gen] 开始生成 {plat_name} 内容...")
    
    # 平台规则硬编码（从v2.3第八节摘录，避免文件解析依赖）
    PLATFORM_RULES = {
        "小红书": """小红书规则：
- 正文300-350字，上限350字，封面3:4竖版
- 标题钩子三类轮换：①数字意外型(具体数字+意外后果) ②反常识型(你以为vs实际上) ③情绪爆发型(事件+情绪emoji)
- 情绪emoji对位：开头😱🤯😭→中间💡🤔→转折✅🙌→结尾🙏👇🤷
- C角度三段式：共情😭→宣泄🔥→求援🙏
- 评论区钩子三选一：选择题/求鉴定/抛争议
- 本地化：标题首句必须有'西安'，正文2-3句内再次出现西安地名
- 敏感词：代缴→帮忙交/找人交/找机构交，私信我→评论区聊聊/主页看看""",
        "朋友圈": """朋友圈规则：
- 字数80-150字，上限150字
- 定位：熟人社交场，文案像朋友动态不是企业宣传
- 结构：故事/场景(1-2句)→简单解决(1句)→轻引导(1句)
- 三条红线：①不刷屏(一天≤2条) ②不卖货感(禁用限时优惠/最后名额) ③不要太长
- 开头钩子三选一：场景型/情绪型/日常型
- 结尾引导三选一：轻推/互动/日常收尾
- 必须配图，推荐手机截图/生活照""",
        "抖音": """抖音规则：
- 15-40秒口播稿(150-300字)，上限300字
- 前3秒决定一切，写完后念一遍
- 结构：前3秒钩子→10秒拉痛点→5秒给结论→结尾抛问题
- 前3秒钩子四选一：①数字爆炸 ②反常识 ③情绪共鸣 ④直接提问
- 每句≤15字，用'你'全程第二人称
- 关键数字上字幕，品牌不上字幕
- 真人出镜最佳，不出镜备选录屏+旁白""",
        "公众号": """公众号规则：
- 字数800-2000字
- 结构：导语故事(100-200字)→背景(2-3段)→干货正文(每500字加##小标题)→结尾轻引导
- 语气：专业不端着，用'你'不用'用户'，用'我们'不用'本公司'
- 标题必须含'西安'+数字/金额，禁用震惊/千万别/不看后悔
- 内容配比：70%干货+20%案例+10%引导
- 每段2-3行，重点数据加粗
- 禁止：我司/本公司/我们是最好的/限时优惠/复制粘贴政策原文""",
    }
    platform_section = PLATFORM_RULES.get(plat_name, f"平台：{plat_name}\n每条最多{max_words}字。")
    print(f"[content_gen] 使用{plat_name}专用规则")
    
    # 提取封面规则
    cover_rules = extract_section(rules, "封面生成规则")
    
    # 基础场景配置（本周方向：社保好处篇）
    today_weekday = today.weekday()
    # 按周轮换方向
    week_num = today.isocalendar()[1]
    direction = "社保好处篇" if week_num % 2 == 1 else "断缴后果篇"
    
    base_context = f"""今天是 {today.strftime('%Y-%m-%d')}，本周方向为「{direction}」。
    
文案规则（摘要）：
- 内容配比：社保（医保）为主角，公积金为配角
- 好处篇要用素材库具体数字：住院报82-92%，年度上限30万，三级医院报88%
- 每篇体现"断缴的缺点 vs 连续的好处"对比
- 每篇植入2-3条公司准则（自然带出）：小程序可查进度 / 每月准时回款/代缴 / 专人对接 / 诚信第一 / 服务至上 / 专业性强
- 禁用AI词汇：综上所述/需要注意的是/建议您/首先其次最后

基础知识库（写死）：
- 医保：断缴次月起统筹报销停，全部自费。连续交：一级医院报92%，三级报88%，年度上限30万，大病还可报
- 公积金贷款：连续≥6个月可贷，首付20%，断缴不能贷
- 落户：三环内居住证3年+社保3年，三环外居住证1年+社保1年
"""

    # ===== 生成三个角度 =====
    angles = ["A", "B", "C"]
    angle_descs = [
        "展示方案型（机构视角，分享客户案例，结尾可引导私信）",
        "用户有解型（我遇到→我解决了，分享攻略）",
        "用户无解型（只抛问题不给方案，引发讨论）",
    ]
    
    all_content = f"# 🟢 {plat_name} · {date_dir}\n\n"
    all_content += f"## 🩺 社保（医保）角度 · 本周方向：{direction}\n\n"
    
    # 封面提示词模板（来自规则文档）
    cover_ratio_map = {
        "小红书": "3:4竖版",
        "朋友圈": "1:1正方形",
        "抖音": "9:16竖版",
        "公众号": "2.35:1横版",
    }
    cover_desc_map = {
        "小红书": "简约温暖风格，浅色渐变背景，温馨可信赖，无人物出镜，整体简洁干净",
        "朋友圈": "真实生活感，手机截图风或简约文字海报，生活化接地气，无需人物",
        "抖音": "醒目冲击力，深底亮字或暖色调，关键数字放大，有真人出镜氛围感",
        "公众号": "专业沉静风格，深蓝/灰色调，简约图文排版，无人物出镜，整体有深度感",
    }
    cover_ratio = cover_ratio_map.get(plat_name, "3:4竖版")
    cover_desc = cover_desc_map.get(plat_name, "简约风格")
    
    for i, angle in enumerate(angles):
        prompt = f"""你是一个社保内容运营专家。

{base_context}

现在需要为「{plat_name}」平台生成一条文案。

平台规则：
{platform_section[:1500]}

封面生成规则：
每条文案必须附带一个封面提示词。
{plat_name}封面规范：{cover_ratio}，{cover_desc}
提示词必须按以下模板（写死）：
```
**封面提示词：** {plat_name}封面图，{cover_ratio}，{cover_desc}，大字「这里写文案标题或关键数字」，小字配社保科普说明
```
提示词格式必须简洁，不要超过3句话，重点突出核心文字和视觉氛围。

请生成以下内容：

### {angle_descs[i]}

1. 一条完整的文案正文（{plat_name}风格，{max_words}字以内）
2. **封面提示词**：严格按上面的模板生成，但将「核心文字」替换为实际标题或者关键数字

输出格式：
```
### {angle} {angle_descs[i]}

**标题（[情绪/类型]）：** [标题文字]

[文案正文]

**封面提示词：** [按模板生成]
```
"""

        print(f"[content_gen]   → 生成角度{angle}...")
        content = call_llm(prompt)
        if content:
            all_content += content + "\n\n---\n\n"
            print(f"[content_gen]     完成 ({len(content)}字)")
        else:
            print(f"[content_gen]     生成失败")
    
    # 写入文件
    main_file = os.path.join(output_dir, pinfo["file"])
    with open(main_file, 'w', encoding='utf-8') as f:
        f.write(all_content)
    print(f"[content_gen] ✅ {pinfo['file']} 已保存 ({len(all_content)}字) [{main_file}]")
    
    # 生成通用素材
    try:
        universal_content = generate_universal_material(rules, base_context, plat_name, date_dir)
        if universal_content:
            uni_file = os.path.join(output_dir, "通用素材.md")
            with open(uni_file, 'w', encoding='utf-8') as f:
                f.write(universal_content)
            print(f"[content_gen] ✅ 通用素材.md 已保存 ({len(universal_content)}字)")
    except Exception as e:
        print(f"[content_gen]   通用素材生成失败: {e}")
    
    return True

def generate_universal_material(rules, base_context, plat_name, date_dir):
    """生成通用素材"""
    direction = base_context.split("方向为「")[1].split("」")[0] if "方向为「" in base_context else "社保好处篇"
    
    prompt = f"""你是一个社保内容运营专家。

{base_context}

今天是 {date_dir}，请为内容生产生成一篇通用素材。

通用素材的作用：为当天各平台内容生产提供故事灵感和切入点参考，不直接对外发布。

输出格式：
```
# 📦 通用素材

## 核心故事（医保角度）
[1-2个简短的真实感故事，包含数字和细节]

## 核心故事（公积金角度）
[1个简短故事]

## 3个切入点
- 角度A切入点：[一句话]
- 角度B切入点：[一句话]
- 角度C切入点：[一句话]

## 可用数据
- [关键数据点1]
- [关键数据点2]
- [关键数据点3]
```
"""

    print(f"[content_gen]   → 生成通用素材...")
    content = call_llm(prompt, max_tokens=2048)
    return content

def main():
    parser = argparse.ArgumentParser(description="统一内容生产脚本")
    parser.add_argument("--platform", required=True, choices=list(PLATFORMS.keys()))
    parser.add_argument("--project", help="抖音内容项目 JSON 文件")
    parser.add_argument("--vocab-id", help="抖音词库 ID；默认读取 OPENCLAW_CONTENT_VOCAB_ID")
    parser.add_argument("--output-base", help="内容输出根目录")
    args = parser.parse_args()
    
    print(f"[content_gen] 平台={PLATFORMS[args.platform]['label']} 开始时间={datetime.datetime.now()}")
    
    success = generate_all(
        args.platform,
        project_path=args.project,
        vocab_id=args.vocab_id,
        output_base=args.output_base,
    )
    
    if success:
        print(f"[content_gen] ✅ 全部完成")
        sys.exit(0)
    else:
        print(f"[content_gen] ❌ 生成失败")
        sys.exit(1)

if __name__ == "__main__":
    main()
