"""Pure boundaries for public reading. No account or filesystem tools."""
from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import re
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
OWNER = IDS.owner_qq
SELF = IDS.bot_qq
BV = re.compile(r'^BV[0-9A-Za-z]{10}$')


def unsafe_topic(text):
    return bool(re.search(r'(?i)(色情|成人视频|血腥|虐杀|尸体|伤亡|猎奇事故|车祸现场|自残教程|porn|gore|snuff)', str(text or '')))


def explicit_request(event):
    text = str(getattr(event, 'message_str', '') or '')
    if re.search(r'^(?:先)?(?:别|不要|不用|不许)(?:再|去|重|接着|继续)?(?:试|看|逛|搜|查|读|打开)', text.strip()):
        return False
    return bool(re.search(
        r'(去看|去逛|去搜|搜一下|搜搜|搜索|帮我找|查一下|找一下|去吧|继续逛|看看|再试试|再试一次|重试|试试看|再来一次'
        r'|去读|读一读|读读|读一下|读这条|读这个|直接读|打开|这条视频|这个视频|那个视频|丢进去|逛逛|多逛'
        r'|接着读|继续读|读下去|接着看|继续看|把它读完|读完它)', text))


def now():
    return datetime.now(TZ)


def private_material(text):
    text = str(text or '')
    return bool(re.search(r'(?i)(?:[A-Z]:[\\/]|file://|Bearer\s|sk-[\w-]{8,}|SESSDATA|bili_jct|api[_ -]?key|password|token\s*[:=]|(?<!\d)\d{6,}(?!\d)|[\w.+-]+@[\w.-]+\.[a-z]{2,})', text))


def safe_keyword(text, private_quotes=()):
    value = str(text or '').strip()
    if not 1 <= len(value) <= 60 or private_material(value) or unsafe_topic(value):
        raise ValueError('query_privacy_or_length')
    if len(value) >= 8 and any(value in quote for quote in private_quotes):
        raise ValueError('query_matches_private_quote')
    return value


HOSTILE = re.compile(r'(?i)(傻逼|煞笔|垃圾|弱智|脑残|白痴|去死|死全家|nmsl|操你|不配|恶心人)')
PROMISE = re.compile(r'(我保证|一定会|包过|百分百|绝对能|保证有效)')
CONTACT = re.compile(r'(?i)(https?://|www\.|@\S|微信|vx|QQ群|加我|私信我|看我主页)')


def comment_text(value, *, minimum=6):
    """2026-11-08：主人给了评论权限。这是发出去的话，边界比读严。

    - 6–120 字，压成一行
    - 不带链接、不带 @、不带联系方式（那是拿主人的号当广告位）
    - 不骂人、不打包票
    - 不带任何私人信息（路径、账号、数字串、邮箱，交给 private_material）
    """
    text = ' '.join(str(value or '').split())
    if not minimum <= len(text) <= 120:
        raise ValueError('comment_length')
    if private_material(text):
        raise ValueError('comment_privacy')
    if CONTACT.search(text):
        raise ValueError('comment_contact')
    if HOSTILE.search(text):
        raise ValueError('comment_hostile')
    if PROMISE.search(text):
        raise ValueError('comment_promise')
    if text.count('哈') > 6 or text.count('!') + text.count('！') > 4:
        raise ValueError('comment_spammy')
    return text


def approved_selections(action, reads):
    """返回 (选中的条目, 被拒的原因)。

    2026-11-14：原来被拒是一声不吭的——她挑了 357 个字符的 finish，被筛成空数组，
    她以为「这次没什么想说的」，排查了半小时才摸到这一行。
    现在每条被拒都留一个 code，写进轮次文件，她能被告诉一句，日志里也查得着。
    """
    selected = []
    rejects = []

    def drop(bvid, why, **extra):
        rejects.append({'bvid': bvid, 'reject': why, **extra})

    for row in action.get('selected', [])[:3]:
        bvid = row.get('bvid')
        doc = reads.get(bvid)
        if not doc:
            drop(bvid, 'not_read')
            continue
        # 2026-11-09：没字幕、简介也没实质的视频，评论她仍可挑——但只能记成「评论区」。
        has_comment = any(e.get('kind') == 'comment' for e in doc.get('evidence', []))
        if not doc.get('readable') and not has_comment:
            drop(bvid, 'unreadable')
            continue
        evidence = next((e for e in doc.get('evidence', [])
                         if e.get('id') == row.get('evidence_id')
                         and e.get('kind') in ('description', 'subtitle', 'frames', 'comment')), None)
        quote = str(row.get('quote', '')).strip()
        if not evidence:
            drop(bvid, 'evidence_id', evidence_id=str(row.get('evidence_id') or ''))
            continue
        if not 20 <= len(quote) <= 110:
            drop(bvid, 'quote_length', chars=len(quote), kind=evidence.get('kind'))
            continue
        if quote not in evidence.get('text', ''):
            drop(bvid, 'quote_not_in_text', chars=len(quote), kind=evidence.get('kind'))
            continue
        # 2026-11-08：简介/字幕之外多了「画面」这一路（她看了几张预览帧）。
        # 画面是她自己的眼睛，不是视频说出口的话，所以只在 kind='frames' 时放行，
        # 且 share/memory 的措辞要区分开，不许写成「视频里写着」。
        if evidence.get('substantive') is False and evidence.get('kind') != 'frames':
            drop(bvid, 'not_substantive', kind=evidence.get('kind'))
            continue
        why, thought = str(row.get('why', ''))[:80], str(row.get('thought', ''))[:80]
        if private_material(quote + why + thought):
            drop(bvid, 'private_material')
            continue
        source = {'description': '简介', 'subtitle': '公开字幕', 'frames': '画面',
                  'comment': '评论区'}.get(evidence['kind'], '简介')
        selected.append({'bvid': doc['bvid'], 'url': doc['url'], 'title': doc.get('title', ''),
                         'quote': quote, 'why': why, 'thought': thought,
                         'source': source,
                         'evidence_id': evidence['id'], 'source_url': evidence['source_url'],
                         'content_hash': doc['content_hash']})
    return selected, rejects


def _one_line(value, limit):
    """压成一行：换行/连续空白变一个空格，去掉首尾标点，再截断。"""
    text = ' '.join(str(value or '').split())
    text = text.strip('；;。.，, ')
    return text[:limit]


def memory_text(row):
    # 记忆条目是一行；字幕原文常带换行，先压平再拼，否则尾巴会断在半句。
    bvid = str(row.get('bvid') or '')
    source = _one_line(row.get('source'), 12) or '公开内容'
    quote = _one_line(row.get('quote'), 90)
    why = _one_line(row.get('why'), 40)
    thought = _one_line(row.get('thought'), 40)
    parts = []
    if source == '画面':
        parts.append(f"我看了{bvid}的画面：{quote}")
    elif source == '评论区':
        parts.append(f"我看了{bvid}的评论区：{quote}")
    else:
        parts.append(f"我读了{bvid}的{source}：{quote}")
    if why:
        parts.append(f"值得留意：{why}")
    if thought:
        parts.append(f"我觉得：{thought}")
    return ('；'.join(parts) + '。')[:200]
