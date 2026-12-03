"""Measure real playback and keep it separate from Bilibili's saved progress."""
import asyncio
from hashlib import sha256
import time

from .client import PublicBlocked, PublicUnavailable
from .owner_contact import positive_id
from .player import BV, EP, PLAY_MODES, WEB, item_url, media_matches, seconds
from .site import history_confirms, history_part, history_point

PAUSE_RETRY_AFTER = 2
PLAY_RETRY_INTERVAL = 4
MAX_PAUSE_RETRIES = 2


def _account_key(site):
    uid = positive_id(getattr(getattr(site, 'binding', None), 'sender', None))
    return sha256(('bili-playback:' + uid).encode()).hexdigest() if uid else ''


def playback_point(state):
    if not state or not state.get('account_key') or not state.get('verified_cid'):
        return None
    point = seconds(state.get('verified_position'))
    part = history_part(state.get('part'))
    if point is None or point <= 0 or not part or not state.get('played_this'):
        return None
    return {'target': state['target'], 'account': state['account_key'], 'cid': state['verified_cid'],
            'part': part, 'position': point, 'played': state['played'], 'ended': bool(state.get('ended'))}


def _official_part(before, view):
    if not before:
        return None
    if before['part']:
        return before['part']
    if before['cid']:
        for page in view.get('pages') or ():
            if positive_id(page.get('cid')) == before['cid']:
                return history_part(page.get('page'))
    return None


def _same_media(history, cid, part):
    return not history or ((not history['cid'] or not cid or history['cid'] == cid)
                           and (not history['part'] or not part or history['part'] == part))


def _resume_plan(checkpoint, before, official_part, cid, part):
    official = before['progress'] if before and _same_media(before, cid, part) else None
    local = (checkpoint if checkpoint and cid and part and checkpoint['cid'] == cid
             and checkpoint['part'] == part and (not official_part or official_part == part)
             and _same_media(before, cid, part) and official != -1 else None)
    if local and local['position'] > (official or 0):
        return local['position'], 'local', local
    if official and official > 0:
        return official, 'official', local
    return None, None, None


async def verify_history(site, browser, target, state, before, *, depart):
    if not state.get('played_this', state.get('played')):
        state['history'] = 'pending' if state.get('played') else 'not_played'
        return
    confirmed = state['history'] == 'confirmed'
    if confirmed and not depart:
        return
    try:
        async with asyncio.timeout(7):
            if depart:
                # Leaving the official player lets it submit its own final progress.
                await browser.open(WEB + '/history')
            for delay in (0, 1.2):
                if delay:
                    await asyncio.sleep(delay)
                after = history_point(await site.history(), target)
                if after and _same_media(after, state.get('cid'), state.get('part')):
                    state['platform_progress'] = after['progress']
                if history_confirms(before, after, state):
                    state['history'] = 'confirmed'
                    return
                if confirmed:
                    return
    except (PublicUnavailable, TimeoutError, OSError):
        pass
    if not confirmed:
        state['history'] = 'pending'


async def watch(site, browser, target, mode, state, check, changed, *, sample_seconds=30, keep_paused=False):
    if mode not in PLAY_MODES or not (BV.fullmatch(target) or EP.fullmatch(target)):
        raise ValueError('invalid_playback')
    if not await site.history_enabled():
        raise PublicUnavailable('native_history_paused')
    view = await site.view(target)
    before = history_point(await site.history(), target)
    site.check()
    account = _account_key(site)
    needs_resume = bool(state.get('after_sample'))
    checkpoint = state.get('resume_checkpoint')
    if (not isinstance(checkpoint, dict) or not account or checkpoint.get('account') != account
            or checkpoint.get('target') != target or checkpoint.get('ended')):
        checkpoint = None
    official_part = _official_part(before, view)
    if (needs_resume and checkpoint and before and before['progress'] == -1
            and _same_media(before, checkpoint['cid'], checkpoint['part'])):
        raise PublicUnavailable('native_sample_already_finished')
    if checkpoint and before and (before['progress'] == -1
            or (before['cid'] and before['cid'] != checkpoint['cid'])
            or (official_part and official_part != checkpoint['part'])):
        checkpoint = None
    if needs_resume and checkpoint is None:
        raise PublicUnavailable('native_sample_resume_unverified')
    state.update(target=target, title=view.get('title') or target, mode=mode, status='opening',
                 position=None, duration=None, played=0.0, played_this=0.0, ended=False,
                 history='waiting', cid='', account_key=account, verified_position=None,
                 verified_cid='', platform_progress=before['progress'] if before else None, pause_retries=0)
    changed()
    url = item_url(target)
    start_part = official_part or (checkpoint['part'] if checkpoint else 1)
    if BV.fullmatch(target) and start_part > 1:
        url += f'?p={start_part}'
    opened = False
    restriction = None
    try:
        await check()
        restriction = await browser.restrict_playback(url, hold=needs_resume)
        opened = True
        await browser.open(url)
        last, progress_at = None, time.monotonic()
        next_start, resume_pending, seek = 0.0, True, None
        await browser.stop_autonext()
        while True:
            await check()
            site.check()
            media = await browser.media() or {}
            clock = time.monotonic()
            if not media_matches(target, media):
                last = None
                if state['played_this'] and media.get('path') != state.get('path'):
                    raise PublicUnavailable('native_player_changed_target')
                if clock - progress_at > 22:
                    raise PublicUnavailable('native_media_missing')
            else:
                current = seconds(media.get('time'))
                duration = seconds(media.get('duration'))
                observed_cid = positive_id(media.get('cid'))
                cid = observed_cid or state['cid'] or positive_id(view.get('cid'))
                part = history_part(media.get('part'))
                if (state['played_this'] and ((observed_cid and observed_cid != state['cid'])
                        or (state.get('part') and part and state['part'] != part))):
                    raise PublicUnavailable('native_player_changed_part')
                state.update(position=current, duration=duration, cid=cid, path=media['path'], part=part)
                seeking = media.get('seeking', False)
                playing_frame = current is not None and not seeking and (
                    media.get('readyState', 4) >= 2 or media.get('ended'))
                if resume_pending and playing_frame and duration:
                    if needs_resume and not observed_cid:
                        if clock - progress_at > 22:
                            raise PublicUnavailable('native_sample_resume_unverified')
                        await asyncio.sleep(.4)
                        continue
                    resume_pending = False
                    desired, source, usable = _resume_plan(checkpoint, before, official_part, observed_cid, part)
                    if needs_resume and not usable:
                        raise PublicUnavailable('native_sample_resume_unverified')
                    if desired is not None and desired < duration and await browser.resume_at(desired):
                        seek = (desired, source, usable, clock + 6)
                        last = None
                        await asyncio.sleep(.4)
                        continue
                    if needs_resume:
                        raise PublicUnavailable('native_sample_resume_unverified')
                if seek is not None:
                    desired, source, usable, deadline = seek
                    if needs_resume and ((observed_cid and observed_cid != usable['cid'])
                            or (part and part != usable['part'])):
                        raise PublicUnavailable('native_sample_resume_unverified')
                    matched = not needs_resume or (observed_cid == usable['cid'] and part == usable['part'])
                    if matched and playing_frame and desired - 1 <= current <= desired + 3:
                        state.update(resume_source=source, resume_position=current)
                        if usable and state.get('same_trial'):
                            state['played'] = usable['played']
                        seek = None
                        last = None
                    elif clock < deadline:
                        last = None
                        await asyncio.sleep(.4)
                        continue
                    else:
                        if needs_resume:
                            raise PublicUnavailable('native_sample_resume_unverified')
                        state['resume_source'] = 'unverified'
                        seek = None
                        last = None
                timeline = media.get('timeline')
                if playing_frame and last is not None and timeline == last[2]:
                    delta = current - last[0]
                    if 0.03 < delta <= min(3.5, (clock - last[1]) * 1.35 + .35):
                        state.setdefault('start_position', last[0])
                        state['played'] += delta
                        state['played_this'] += delta
                        state['verified_position'] = current
                        state['verified_cid'] = observed_cid or (
                            state['verified_cid'] if media.get('ended') else '')
                        state['status'] = 'playing'
                        progress_at = clock
                last = (current, clock, timeline) if playing_frame else None
                if state['played_this'] and media.get('ended'):
                    state.update(ended=True, status='finished')
                    break
                if mode == 'sample' and state['played'] >= sample_seconds and state['played_this']:
                    state['status'] = 'sampled'
                    break
                idle = clock - progress_at
                if idle > (30 if state['played_this'] else 22):
                    reason = ('native_player_paused' if state['played_this'] and media['paused']
                              else 'native_playback_stalled')
                    raise PublicUnavailable(reason)
                may_start = (not state['played_this'] or
                             idle >= PAUSE_RETRY_AFTER and state['pause_retries'] < MAX_PAUSE_RETRIES)
                if (media['paused'] and not seeking and clock >= next_start and may_start
                        and not (needs_resume and (resume_pending or seek is not None))):
                    await check()
                    if state['played_this']:
                        state['pause_retries'] += 1
                    await browser.start_media()
                    next_start = clock + PLAY_RETRY_INTERVAL
            changed()
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        state['status'] = 'paused' if state['played'] else 'cancelled'
        raise
    except PublicUnavailable as error:
        state.update(status='blocked' if isinstance(error, PublicBlocked) else 'stalled', reason=error.reason)
        raise
    finally:
        if opened:
            try:
                async with asyncio.timeout(7):
                    await browser.pause()
                    await browser.remove_restriction(restriction)
                    await verify_history(site, browser, target, state, before,
                                         depart=not (keep_paused and state['status'] == 'sampled'))
            except (PublicUnavailable, TimeoutError, OSError):
                pass
        if state['history'] != 'confirmed':
            state['history'] = 'pending' if state['played'] else 'not_played'
        changed()
    return before
