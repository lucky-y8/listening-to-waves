import {lang,t} from './i18n.js'
import {confirmAction} from './controls.js'

const count=n=>n==null?'—':n.toLocaleString(lang)
const signed=n=>n==null?'—':(n>0?'+':'')+count(n)
const pct=(n,base)=>base?(n*100/base).toFixed(1)+'%':'—'
const levels=['positive','neutral','negative']
const label=(k,n)=>`<span>${t(k)} <b>${n}</b></span>`

export function rowFeedback(item,order) {
  const parts=[]
  if(order==='growth') parts.push(t('delta')+' '+signed(item.heat_delta))
  if(item.sampled) parts.push(t('sampleSize',count(item.sampled)),t('negative')+' '+count(item.negative_count))
  if(item.surge_at) parts.push(t('outbreak'))
  else if(item.signal_at) parts.push(t('commentRisk'))
  return parts.length?`<small class="rankSummary discussionLine">${parts.join(' · ')}</small>`:''
}

function history(rows,time) {
  if(!rows.length)return ''
  const max=Math.max(...rows.map(r=>r.heat),1)
  const last=rows[rows.length-1]
  return `<details class="history"><summary>${t('history')} · ${rows.length} <b>${t('delta')} ${signed(last.delta)}</b></summary>
    <small>${t('historyHint')}</small>
    ${rows.map(r=>`<div><time>${time(r.stamp)}</time><span><i style="width:${r.heat*100/max}%"></i></span>
    <b>${count(r.heat)}</b><em>${signed(r.delta)}</em></div>`).join('')}</details>`
}

function commentImport() {
  return `<details class="briefPlan commentImport"><summary>${t('attachComments')}</summary>
    <p>${t('attachHint')}</p>
    <button type="button" class="link" data-comment-template>${t('template')}</button>
    <label>${t('attachFile')}<input type="file" accept=".json,application/json" data-comment-file></label>
    <button type="button" data-add-comments>${t('attachSubmit')}</button>
    <small role="alert"></small>
  </details>`
}

export function discussion({api,esc,time,toast,dialog,modal,options,refresh,handle,download,reopen}) {
  async function read(el,path,m,order='hot',offset=0) {
    const data=await api(path+'/discussion?order='+order+'&offset='+offset)
    if(!el.isConnected)return
    const {sentiments:s,total,clusters,keywords}=data
    const zhihu=m.source==='zhihu'
    const orders=['hot',...(data.has_dates?['recent']:[]),'negative','risk']
    const orderLabel=key=>key==='hot'&&!data.has_likes?t('allComments'):t('talk_'+key)
    const root=el.querySelector('.responses')
    const briefHTML=r=>`<b>${t(data.briefing?'autoResult':'manualBrief')} · ${t(r.method)} · ${time(r.stamp)} UTC</b>
      <p>${esc(r.summary)}</p><div>${t('sampleSize',r.total)} · ${t('negative')} ${count(r.sentiments.negative||0)} · ${t('risk'+r.risk)}</div>
      <p>${esc(r.action||t(r.risk>=2?'verifyRisk':'followEvent'))}</p>`
    if(!root)el.innerHTML=`${history(data.history,time)}
      <div class="talkHead"><h3>${t('commentList')}</h3>
        <button type="button" class="link" data-brief>${t(data.briefing?'briefHide':'brief')} ↗</button></div>
      ${data.pending?`<small>${t('queuedBrief')}</small>`:''}
      <section class="brief" ${data.briefing?'':'hidden'}>${data.briefing?briefHTML(data.briefing):''}</section>
      ${data.highlights?`<p class="methodNote">${t('zhSampleHint',data.highlights)}</p>`:''}
      ${total?`<div class="feedbackStats">
        <div>${label('obtained',count(total)+' / '+count(m.comments))}${label('negativeRatio',pct(s.negative||0,total))}</div>
        <div class="splitBar">${levels.map(k=>`<i class="${k}" style="width:${(s[k]||0)/total*100}%"></i>`).join('')}</div>
        <div>${levels.map(k=>label(k,count(s[k]||0))).join('')}</div>
        <div class="riskSplit">${label('riskOrigin',t('risk'+m.post_risk))}${label('commentLevel',t('risk'+m.discussion_risk))}</div>
        ${m.signal_at?'<small>'+t('escalatedAt')+' · '+time(m.signal_at)+' UTC</small>':''}
        ${m.surge_at?'<small> · '+t('outbreak')+' · '+time(m.surge_at)+' UTC</small>':''}
      </div>
      <div class="topics">${keywords.map(([term,n])=>`<span>${esc(term)} · ${n}</span>`).join('')}</div>
      ${Object.keys(clusters).length?`<small>${t('topics')} · ${Object.entries(clusters).map(([k,n])=>t(k)+' '+n).join(' / ')}</small>`:''}
      <p class="methodNote">${t('commentRule',data.sampled)}</p>`:zhihu?`<div class="feedbackStats">${label('obtained','0 / '+count(m.comments))}</div><p>${t('zhNoSample')}</p>`:`<p>${t('noDetails')}</p>`}
      ${commentImport()}
      <section class="responses"></section>
      ${total||data.history.length?`<button type="button" class="link" data-clear>${t('clearDiscussion')}</button>`:''}`
    const replies=el.querySelector('.responses')
    replies.innerHTML=total?`<div class="feedOrder">${orders.map(key=>`<button type="button" aria-pressed="${key===order}" data-order="${key}">${orderLabel(key)}</button>`).join('')}</div>
      ${data.items.map(r=>`<div class="reply">
        <div class="byline">${zhihu&&r.origin==='api'?`<strong>${t('zhFeatured')}</strong>`:
          `<strong>${esc(r.author||t('anonymous'))}</strong><time>${r.published_at?time(r.published_at)+' UTC':'—'}</time><span>${t('likes')} ${count(r.likes)}</span>`}</div>
        ${r.reply?`<blockquote>↳ ${esc(r.parent||t('parentUnknown'))}</blockquote>`:''}
        <p dir="auto">${esc(r.text)}</p><div class="byline"><span class="${r.sentiment}">${t(r.sentiment)}</span>
        <span>${t(r.topic)}</span><b class="risk${r.risk}">${t('risk'+r.risk)}</b></div>
      </div>`).join('')||`<p>${t('none')}</p>`}
      ${offset||data.more?`<div class="talkHead"><button type="button" data-shift="-20" ${offset?'':'disabled'}>${t('prev')}</button>
       ${offset/20+1}<button type="button" data-shift="20" ${data.more?'':'disabled'}>${t('nextPage')}</button></div>`:''}`:''
    if(root) replies.scrollIntoView({block:'nearest'})
    el.onclick=e=>{
      const b=e.target.closest('button')
      if(!b)return
      handle(async()=>{
        if(b.hasAttribute('data-comment-template')){
          const rows=[{external_id:'c1',text:t('sampleComment'),likes:3},
            {external_id:'c2',parent_id:'c1',text:t('samplePost'),author:t('sampleAuthor')}]
          download(new Blob([JSON.stringify(rows,null,2)],{type:'application/json'}),'comments.json')
        }else if(b.hasAttribute('data-add-comments')){
          const file=el.querySelector('[data-comment-file]').files[0]
          const warning=el.querySelector('.commentImport [role=alert]')
          warning.textContent=''
          let result
          try{
            if(!file || file.size>3000000)throw Error('invalid')
            const rows=JSON.parse(await file.text())
            if(!Array.isArray(rows)||!rows.length||rows.length>100)throw Error('invalid')
            result=await api(path+'/discussion','POST',rows)
          }catch(e){
            if(!(e instanceof SyntaxError)&&!['invalid_settings','invalid'].includes(e.message))throw e
            warning.textContent=t('attachInvalid')
            return
          }
          modal.close()
          await refresh()
          await reopen(m.id)
          const feedback=modal.querySelector('.commentImport summary')
          const message=t('attachOK',result.added)+(result.escalated?' · '+t('commentRisk'):'')
          if(feedback)feedback.textContent+=' · '+message
          else toast(message)
        }else if(b.hasAttribute('data-brief')){
          const section=el.querySelector('.brief')
          if(!section.textContent){
            const r=await api(path+'/brief','POST')
            section.innerHTML=briefHTML(r)
          }
          section.hidden=!section.hidden
          b.textContent=t(section.hidden?'briefShow':'briefHide')
        }else if(b.hasAttribute('data-clear')){
          if(await confirmAction(t('clearDiscussHint'))){
            await api(path+'/discussion','DELETE')
            modal.close()
            await refresh()
          }
        }else{
          const next=b.dataset.order||order
          await read(el,path,m,next,b.dataset.shift?offset+Number(b.dataset.shift):0)
          replies.scrollIntoView({block:'start'})
        }
      })
    }
  }

  async function center(base){
    const data=await api(base+'/connectors')
    const render=(source,mode)=>{
      const row=data.connectors.find(x=>x.source===source)
      const available={...(source==='douyin'?{keyword:t('keywordFeed')}:{}),...(data.partner?{partner:t('partnerFeed')+' · '+data.partner}:{})}
      mode=mode||(available[row?.mode]?row.mode:Object.keys(available)[0])
      const date=new Date((row?.expires||Date.now()/1000+30*86400)*1000).toISOString().slice(0,10)
      dialog('connectors',`<div class="connectorCards">${[...new Set([...data.sources,...data.connectors.map(r=>r.source)])].map(k=>{
        const g=data.connectors.find(x=>x.source===k)
        return `<button type="button" data-pick="${k}" aria-pressed="${k===source}">${t(k)}<small>${g?t(g.status):t('defaultAdapter')}</small></button>`
      }).join('')}</div>
      ${row?`<div class="brief">${t(row.mode==='keyword'?'keywordFeed':'partnerFeed')} · ${t(row.status)}<p>${t('usedCalls')} ${row.used} / ${row.quota} · ${t('failures')} ${row.failures}</p>
        <small>${t('feedOk')} ${time(row.last_ok)} UTC</small>
        <button type="button" class="link" data-revoke>${t('revokeFeed')}</button></div>`:''}
      <details class="briefPlan"><summary>${t('autoBrief')} · ${data.auto_brief?t('briefOn'):t('briefOff')}</summary>
        <p>${t('autoHint')}</p>
        <label class="toggle">${t('autoBrief')}<span class="switch"><input type="checkbox" role="switch" data-auto ${data.auto_brief?'checked':''}><span></span></span></label>
      </details>
      ${source==='zhihu'&&!row?`<p class="methodNote">${t('zhSearchInfo')}</p>`:''}
      ${mode||row||source!=='zhihu'?`<p>${t('connectorHint')}</p>`:''}
      ${mode&&data.sources.includes(source)?`<form id="feedSettings" autocomplete="off">
        <label>${t('feedMode')}<select name="mode">${options(available,mode)}</select></label>
        ${mode==='keyword'?`<p>${t('dyHint')}</p><label>User access token<input type="password" required name="user_token" autocomplete="new-password"></label>`:''}
        <label>${mode==='keyword'?'Client token':'Bearer token'}<input type="password" required name="token" autocomplete="new-password"></label>
        <label>${t('approval')}<input name="evidence" required minlength="2" maxlength="160" value="${esc(row?.evidence)}"></label>
        <label>${t('validUntil')}<input name="expires" type="date" required value="${date}"></label>
        <div class="talkHead"><label>${t('retention')}<input type="number" name="days" required min="1" max="365" value="${row?.days||30}"></label>
        <label>${t('monthlyCalls')}<input type="number" name="quota" required min="1" max="10000000" value="${row?.quota||1000}"></label></div>
        <button class="primary">${t('save')}</button>
      </form>`:source==='zhihu'&&!row?'':`<small>${t('needFeed')}</small>`}`)
      for(const b of modal.querySelectorAll('[data-pick]')) b.onclick=()=>render(b.dataset.pick)
      const toggle=modal.querySelector('[data-auto]')
      toggle.onchange=()=>handle(async()=>{
        const active=toggle.checked
        toggle.checked=data.auto_brief
        if(!await confirmAction(t('autoHint')))return
        const result=await api(base+'/briefs?enabled='+active,'PUT')
        data.auto_brief=result.auto_brief
        render(source,mode)
        toast(t('saved'))
      })
      const form=modal.querySelector('#feedSettings')
      if(form){
        form.elements.mode.onchange=()=>render(source,form.elements.mode.value)
        form.onsubmit=e=>{
          e.preventDefault();e.stopPropagation()
          handle(async()=>{
            const input=Object.fromEntries(new FormData(form))
            input.expires=Date.parse(input.expires+'T00:00:00Z')/1000
            await api(base+'/connectors/'+source,'PUT',input)
            modal.close()
            await refresh()
            toast(t('saved'))
          })
        }
      }
      const revoke=modal.querySelector('[data-revoke]')
      if(revoke)revoke.onclick=()=>handle(async()=>{
        if(!await confirmAction(t('revokeHint')))return
        await api(base+'/connectors/'+source,'DELETE')
        modal.close()
        await refresh()
      })
    }
    render(data.sources[0])
  }
  return {read,center}
}
