import {resetReveal, reveal} from './reveal.js'
import {cancelDictation, finishDictation} from './dictation.js'
import {setSoundScene} from './sound.js'
const el = id => document.getElementById(id)
let epoch = 0, player = null, rid = null, timer, busy = false
let displayedRun = null, sceneKey = null, freshRun = null, refreshNumber = 0
let routesKey = null
for(const id of ['character-panel','situation-panel']){
  const panel=el(id), key='table.open.'+id
  panel.open=localStorage.getItem(key)!=='false'
  panel.addEventListener('toggle',()=>localStorage.setItem(key,String(panel.open)))
}
let confirmOnEnter = null
const pendingInjuries = new Map()
let actualHp = null, actualCondition = null
function displayHealth(){
  if(actualHp == null) return
  const pending = [...pendingInjuries.values()].reduce((sum,damage)=>sum+damage,0)
  const shown = Math.min(3, actualHp + pending)
  el('hp-value').textContent = shown+' / 3'
  el('condition-value').textContent = shown===actualHp ? actualCondition : ['Погиб','Едва держишься','Ранен','Цел'][shown]
}
const keys = new Map()
const notice = text => {el('notice').textContent = text}
const saved = () => el('adventure').value + '.run.' + player.user_id
const selectionKey = () => 'table.adventure.' + player.user_id
const stories = {
  beacon: {title:'Погасший маяк', revision:5, intro:'Из порта пришёл вызов по радио. В тумане к острову подходит шхуна.'},
  backrooms: {title:'Backrooms · Нулевой этаж', revision:8, intro:'Последняя доставка смены. Клиент ждёт с пиццей на подземной парковке, у лифта.'}
}
async function api(path, method='GET', body) {
  const headers = {}, signature = [player?.user_id,path,JSON.stringify(body)].join('|')
  if (method === 'POST' && path.startsWith('/runs')) {
    if (!keys.has(signature)) keys.set(signature,crypto.randomUUID())
    headers['Idempotency-Key'] = keys.get(signature)
  }
  if(body) headers['Content-Type']='application/json'
  const res = await fetch(path,{method,headers,body:body && JSON.stringify(body)})
  if(res.status < 500) keys.delete(signature)
  if(res.status === 401 && player) session(null)
  if(!res.ok) {
    const err = new Error(({401:'Проверьте имя и пароль.',404:'Прохождение недоступно.',409:'Состояние изменилось или имя уже занято.',422:'Проверьте введённые данные.'})[res.status] || 'Сервис временно недоступен.')
    err.status = res.status
    throw err
  }
  return res.status === 204 ? null : res.json()
}
async function action(fn) {
  if(busy) return
  busy=true; el('adventure').disabled=true; el('microphone').disabled=true; notice('')
  try {await fn()} catch(e){notice(e.message)} finally {busy=false; el('adventure').disabled=false; el('microphone').disabled=false}
}
function session(user) {
  epoch++; clearTimeout(timer); keys.clear(); player=user; rid=null
  el('welcome').hidden=!!user; el('table').hidden=!user; el('account').hidden=!user
  el('player').textContent=user?.username || ''; el('pass').value=''; el('journal').replaceChildren()
  el('sheet').replaceChildren(); el('reading').hidden=true; el('words').value=''; el('move').hidden=true
  if(user){
    const last=localStorage.getItem(selectionKey())
    el('adventure').value=Object.hasOwn(stories,last)?last:localStorage.getItem('beacon.run.'+user.user_id)?'beacon':'backrooms'
  }
  showAdventure()
}
function showAdventure(){
  setSoundScene(null)
  routesKey=null; el('route-hint').open=false
  confirmOnEnter=null; cancelDictation(); pendingInjuries.clear(); actualHp=null
  resetReveal(); sceneKey=null; freshRun=null; epoch++; clearTimeout(timer); displayedRun=null; rid=null
  const which=el('adventure').value, story=stories[which]
  el('kind').value=which==='backrooms'?'action':'question'; el('kind').onchange()
  document.body.style.removeProperty('--room-cover')
  delete document.body.dataset.room
  document.body.dataset.story=player?which:''
  document.title=el('table-title').textContent=player?story.title:'Игровой стол'
  el('sheet').replaceChildren(); el('journal').replaceChildren(); el('words').value=''
  el('reading').hidden=true; el('move').hidden=true
  for(const id of ['hero','role','bio','goal','briefing','knowledge','note']) el(id).replaceChildren()
  for(const id of ['mission','background','discoveries','routes']) el(id).hidden=true
  el('scene').textContent=story.title; el('description').textContent=story.intro
  el('start').hidden=false; el('start').textContent='Начать приключение'
  if(player) {rid=localStorage.getItem(saved()); if(rid) refresh()}
}
el('adventure').onchange=()=>{localStorage.setItem(selectionKey(),el('adventure').value); notice(''); showAdventure()}
function node(tag,text,cls) {
  const n=document.createElement(tag); n.textContent=text; if(cls)n.className=cls; return n
}
function decision(t,op,title,edit=false) {
  const b=node('button',title)
  b.dataset.operation=op
  b.onclick=()=>action(async()=>{
    if(el('move').inert) return
    cancelDictation()
    const active=epoch
    try {await api('/runs/'+rid+'/turns/'+t.turn_id+'/'+op,'POST')}
    finally {if(active===epoch) await refresh()}
    if(edit && active===epoch) {el('words').value=t.input.text; el('kind').value='action'; el('words').focus()}
  })
  return b
}
function entry(t, animate, onFrame, changedScene, ending, describesRoom) {
  const parts=[]
  const e=node('section','','entry')
  e.append(node('span',t.input.mode==='action'?'Действие':'Вопрос','meta'),node('p',t.input.text))
  if(t.proposal) {
    e.append(node('strong',t.proposal.label+(t.proposal.dc===null?' · без броска':' · сложность '+t.proposal.dc)),node('br',''),
      decision(t,'confirm','Подтвердить'),decision(t,'cancel','Исправить',true),decision(t,'cancel','Отменить'))
  }
  function appendPart(text, cls) {
    const element=node('p',animate?'':text,cls)
    e.append(element)
    if(animate) parts.push([element,text])
  }
  if(t.status==='narrated' && t.outcome?.die!=null) appendPart('Бросок '+t.outcome.die+' + '+t.outcome.bonus+' = '+t.outcome.total+' · '+(t.outcome.success?'успех':'неудача'))
  const statuses={queued:'Мастер обдумывает реплику…',applied:'Мастер описывает исход…',cancelled:'Действие отменено',stale:'Мир изменился. Отправьте реплику заново.',failed:'Ответ не получен. Попробуйте ещё раз.'}
  const reply=t.text || t.answer?.text
  const response=node('p',animate && reply?'':reply || statuses[t.status] || '')
  e.append(response)
  if(animate && reply) parts.push([response,reply])
  const arrival=t.outcome?.scene_entry || changedScene
  if(arrival && !ending && t.status==='narrated'){
    const fragment=node('section','','scene-entry')
    const description=node('p',animate?'':arrival.description)
    const title=node('h3',animate?'':arrival.title)
    fragment.append(title,description)
    if(animate) parts.push([title,arrival.title],[description,arrival.description])
    e.append(fragment)
  }
  if(t.answer?.sources.length) e.append(node('small','Источники: '+t.answer.sources.join(', '),'meta'))
  if(t.status==='narrated' && t.outcome?.effect.damage) appendPart('−'+t.outcome.effect.damage+' HP','injury')
  if(ending && t.status==='narrated'){
    appendPart(ending.description)
    const title=node('h3',animate?'':ending.title,'ending-title')
    e.append(title)
    if(animate) parts.push([title,ending.title])
  }
  if(parts.length) reveal(parts,{onFrame,scene:!!(arrival || t.outcome?.effect.damage || t.outcome?.effect.ending || describesRoom),typewriter:!!(arrival || ending),onComplete:ending?.show,onInjury:()=>{
    pendingInjuries.delete(t.turn_id)
    displayHealth()
  }})
  e.dataset.status=t.status; e.dataset.turn=t.turn_id
  return e
}
async function refresh() {
  const active=epoch,id=rid, request=++refreshNumber
  clearTimeout(timer)
  if(!id) return
  try {
    const [world,turns]=await Promise.all([api('/runs/'+id),api('/runs/'+id+'/turns')])
    if(active!==epoch || rid!==id || request!==refreshNumber) return
    const state=world.state
    const v=world.view
    const opening=displayedRun!==id
    const loss=world.adventure==='backrooms' && world.revision>=8 && state.hp===0 && state.ending==='lost'
    const readingLoss=loss && (!opening || turns.some(t=>t.status==='applied')) && el('scene').textContent!==v.ending
    setSoundScene(!state.ending || readingLoss ? state.scene : null, state.facts)
    if(world.adventure==='backrooms' && world.revision>=5 && (!state.ending || readingLoss)){
      document.body.dataset.room=state.scene
      document.body.style.setProperty('--room-cover', 'url("/assets/backrooms/'+encodeURIComponent(state.scene)+'.webp")')
    } else {
      delete document.body.dataset.room
      document.body.style.removeProperty('--room-cover')
    }
    const latest=stories[world.adventure].revision
    el('start').hidden=readingLoss || (!state.ending && world.revision>=latest)
    el('start').textContent=world.revision<latest?'Начать новую редакцию':'Новое приключение'
    const animate=!opening || freshRun===id
    if(opening){pendingInjuries.clear();cancelDictation();resetReveal();sceneKey=null;el('journal').replaceChildren()}
    el('hero').textContent=v.hero.name; el('role').textContent=v.hero.role; el('bio').textContent=v.hero.bio
    el('goal').textContent=v.hero.goal; el('mission').hidden=!!state.ending
    if(opening) el('briefing').textContent=v.briefing || ''; el('background').hidden=!v.briefing
    if(displayedRun!==id){
      el('background').open=world.version===0
      el('reading').open=false
      displayedRun=id
    }
    el('knowledge').replaceChildren(...v.knowledge.map(f=>node('li',f)))
    el('discoveries').hidden=!v.knowledge.length
    const rows=[['Состояние',v.condition],state.hp===undefined?['Ловкость',(state.dex>=0?'+':'')+state.dex]:['Здоровье',state.hp+' / 3'],
      ['В сумке',v.inventory.join(' · ') || 'Пусто']]
    el('routes').hidden=!v.map
    el('visited').replaceChildren(...(v.map || []).flatMap(room=>[node('dt',room.room),node('dd',room.neighbors.join(' · ') || 'Соседние комнаты пока не исследованы')]))
    const nextRoutes=JSON.stringify([id,state.scene,v.exits])
    if(routesKey!==nextRoutes){
      routesKey=nextRoutes
      el('route-hint').open=false
      el('exits').replaceChildren(...(v.exits || []).map(label=>{
        const b=node('button',label)
        b.onclick=()=>{cancelDictation();el('kind').value='action'; el('kind').onchange(); el('words').value=label; el('move').requestSubmit()}
        return b
      }))
    }
    el('sheet').replaceChildren(...rows.flatMap(([label,value])=>[node('dt',label),node('dd',value)]))
    actualHp = state.hp
    actualCondition = v.condition
    if(actualHp != null){
      const values = el('sheet').querySelectorAll('dd')
      values[0].id='condition-value'; values[1].id='hp-value'
      for(const t of turns){
        if(t.outcome?.effect.damage && (t.status==='applied' ||
            (animate && t.status==='narrated' && !el('journal').querySelector('[data-status="narrated"][data-turn="'+t.turn_id+'"]')))){
          pendingInjuries.set(t.turn_id,t.outcome.effect.damage)
        }
      }
      displayHealth()
    }
    el('reading').hidden=!v.reading
    el('note').textContent=v.reading || ''
    const journal=el('journal')
    const atEnd=journal.scrollHeight-journal.scrollTop-journal.clientHeight<24
    const rowsById=new Map([...journal.children].map(row=>[row.dataset.turn,row]))
    let follow=atEnd
    const scroll=()=>{
      if(follow) journal.scrollTop=journal.scrollHeight
    }
    journal.onscroll=()=>{follow=journal.scrollHeight-journal.scrollTop-journal.clientHeight<24}
    const heading=v.ending || v.title
    const key=JSON.stringify([heading,v.description])
    const showSituation=()=>{
      el('scene').textContent=heading
      el('description').textContent=v.description
      if(loss){
        setSoundScene(null)
        delete document.body.dataset.room
        document.body.style.removeProperty('--room-cover')
        el('start').hidden=false
      }
    }
    if(!readingLoss) showSituation()
    if(opening && world.version===0){
      const intro=node('section','','entry')
      const parts=[]
      for(const [tag,text] of [['p',v.briefing],['h3',heading],['p',v.description]]){
        if(!text) continue
        const part=node(tag,animate?'':text)
        intro.append(part)
        parts.push([part,text])
      }
      journal.append(intro)
      if(animate) reveal(parts,{scene:true,typewriter:true,onFrame:scroll})
    }
    for(const t of turns){
      const old=rowsById.get(t.turn_id)
      if(old?.dataset.status===t.status) continue
      const changed=!opening && sceneKey!==key && t.status==='narrated' && t.base_version+1===world.version
      const ending=loss && t.outcome?.effect.ending==='lost' ? {title:v.ending,description:v.description,show:showSituation} : null
      const next=entry(t,animate,scroll,changed?{title:heading,description:v.description}:null,ending,t.answer?.text===v.description)
      if(old) old.replaceWith(next)
      else journal.append(next)
    }
    const awaitingMaster=turns.some(t=>t.status==='queued' || t.status==='applied')
    const proposal=awaitingMaster ? null : turns.findLast(t=>t.status==='proposed' && t.base_version===world.version)
    confirmOnEnter=proposal ? journal.querySelector('[data-turn="'+proposal.turn_id+'"] [data-operation="confirm"]') : null
    for(const button of journal.querySelectorAll('[data-operation="confirm"]')){
      button.textContent=button===confirmOnEnter?'Подтвердить · Enter':'Подтвердить'
    }
    if(!turns.some(t=>t.status==='applied')) sceneKey=key
    if(atEnd) journal.scrollTop=journal.scrollHeight
    if(state.ending) cancelDictation()
    el('move').hidden=!!state.ending
    if(turns.some(t=>['queued','applied'].includes(t.status))) timer=setTimeout(refresh,1000)
  } catch(e) {
    if(active!==epoch) return
    notice(e.message)
    if(e.status===404){setSoundScene(null);localStorage.removeItem(saved());rid=null;el('start').hidden=false}
    else if(player) timer=setTimeout(refresh,2500)
  }
}
el('mode').onchange=()=>{
  const reg=el('mode').value==='register'
  el('pass').autocomplete=reg?'new-password':'current-password'
  el('auth').querySelector('button').textContent=reg?'Создать аккаунт':'Войти'
  notice(reg?'Имя: 3–32 знака (a–z, цифры, _). Пароль: от 10 символов.':'')
}
el('auth').onsubmit=e=>{e.preventDefault();action(async()=>session(await api('/auth/'+el('mode').value,'POST',{username:el('nameField').value,password:el('pass').value})))}
el('leave').onclick=()=>action(async()=>{await api('/auth/logout','POST');session(null)})
el('start').onclick=()=>action(async()=>{cancelDictation();const r=await api('/runs','POST',{adventure:el('adventure').value});rid=r.run_id;freshRun=rid;localStorage.setItem(saved(),rid);await refresh()})
el('kind').onchange=()=>{cancelDictation();el('words').placeholder=el('kind').value==='action'?(el('adventure').value==='backrooms'?'Что делает Саша? Например, проводит ладонью по стене…':'Что ты делаешь?'):'Что ты хочешь узнать?'}
el('move').onsubmit=e=>{
  e.preventDefault()
  if(el('move').inert || finishDictation() || busy) return
  const field=el('words'), text=field.value.trim()
  if(!text) return
  action(async()=>{
    const id=rid
    await api('/runs/'+id+'/turns','POST',{mode:el('kind').value,text})
    if(id!==rid) return
    confirmOnEnter=null
    if(field.value.trim()===text) field.value=''
    await refresh()
  })
}
document.addEventListener('keydown', event=>{
  if(event.key!=='Enter' || event.isComposing || event.keyCode===229 || event.shiftKey || event.ctrlKey ||
     event.altKey || event.metaKey || el('table').hidden || el('move').hidden) return
  const focus=event.target
  if(focus.isContentEditable || focus.closest('select,input,a,summary')) return
  const button=focus.closest('button')
  if(button && button!==el('microphone') && button!==el('move').querySelector('[type="submit"]')) return
  if(button===el('microphone') && !el('words').readOnly) return
  event.preventDefault()
  if(event.repeat || busy || finishDictation()) return
  if(el('words').value.trim()) el('move').requestSubmit()
  else confirmOnEnter?.click()
})
api('/auth/me').then(session).catch(()=>session(null))
