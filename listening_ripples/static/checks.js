import {t} from './i18n.js'
import {icon} from './graphics.js'

export function pipelineCheck(info, monitor, {btn, badge, time, esc}) {
  const {counts:c, results, sources, channels, team} = info
  const heading = (symbol, label, action, link) =>
    `<div class="checkHeading">${icon(symbol,17)}<strong>${t(label)}</strong>${btn(action,link,null,'link')}</div>`
  const line = (label, text, warn=false) =>
    `<div class="checkLine"><b>${label}</b><span class="${warn?'warn':''}">${text}</span></div>`
  const stats = r => {
    if(!r) return ''
    if(r.status!=='ok') return `<div class="warn">${esc(t(r.status))}</div>`
    const known=Math.max(0,r.received-r.added-(r.filtered||0))
    return `<div>${[t('checkReceived',r.received),t('checkNew',r.added),
      r.filtered&&t('filtered',r.filtered),known&&t('checkKnown',known),
      r.comments_added&&t('sampleSize',r.comments_added),r.partial&&t('partialFeed')]
      .filter(Boolean).join(' · ')}</div>`
  }
  const metrics = [['checkMatches',c.posts],['comments',c.comments],['geoAlerts',c.alerts],['checkUnread',c.unread]]
  const methods = [t('checkModel',c.posts-c.rules-c.fallback),t('checkRules',c.rules),
    c.fallback&&t('checkFallback',c.fallback),(info.semantic||c.vectors)&&t('checkVectors',c.vectors)]
  const latest = info.running?t('running'):results.job?t('failed'):
    [results.import?t('checkImported'):t('checkRun'),time(info.last_run)+(info.last_run?' UTC':'')].join(' · ')

  return `<div class="pipeline">
    <div class="checkTop"><strong>${esc(monitor.keyword)}</strong>${btn('checks','refresh','refresh','plain',true)}</div>
    <div class="checkStats">${metrics.map(([key,n])=>`<div><b>${n}</b>${t(key)}</div>`).join('')}</div>
    <small>${t('checkScope')}</small>
    <section>${heading('radio','sources','connectors','connectors')}
      ${line(t('checkMode'),t(info.schedule),!['manual','active'].includes(info.schedule))}
      <div class="${results.job?'warn':''}">${latest}</div>
      ${stats(results.import)}
      ${Object.entries(sources).map(([source,state])=>
        line(badge(source),esc(t(state)),state!=='configured')+stats(results[source])).join('')}
    </section>
    <section>${heading('model','checkAnalysis','preferences','preferences')}
      ${c.posts?`<div>${t('checkOrigin',c.api)} · ${t('checkImports',c.imports)}</div>
        <div>${methods.filter(Boolean).join(' · ')}</div>`:t('checkEmpty')}
      ${Object.values(results).some(r=>r.semantic==='unavailable')?`<div class="warn">${t('semanticUnavailable')}</div>`:''}
      ${line(t('threshold'),t('risk'+monitor.threshold))}
    </section>
    <section>${heading('timer','checkPush','schedulePush','pushTitle')}
      ${channels.map(ch=>{
        const name=ch.provider==='email'?'mailChannel':ch.provider
        const status=ch.state==='briefOn'?t(ch.instant?'instant':'checkSchedule'):esc(t(ch.state))
        const daily=ch.report_at?`${t('aiDaily')} · ${esc(ch.report_at)} UTC+8`:''
        return line(t(name),status,ch.state!=='briefOn')+(ch.state==='briefOff'?'':`
          <div>${t('checkQueue',ch.pending)}${ch.report_pending?' · '+t('checkReport',ch.report_pending):''}</div>
          ${daily?`<div>${daily}</div>`:''}
          ${ch.last_status?`<div>${t('checkChannel')} · ${esc(t(ch.last_status))}</div>`:''}`)
      }).join('')||t('checkNoChannel')}
    </section>
    <section>${heading('user','team','linkTask',team?'manageLink':'teamLink')}
      ${esc(t(team||'checkUnlinked'))}
    </section>
  </div>`
}
