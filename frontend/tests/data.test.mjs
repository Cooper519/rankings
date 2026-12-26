/** 在实际导出的五榜上跑前端索引，使用开发依赖中已有的 esbuild 直接编译 TypeScript。 */
import { build } from 'esbuild'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import assert from 'node:assert/strict'

const result = await build({
  stdin: { contents: ['hooks/useData','data/loaders','data/search','utils/countdown','utils/export','store/likes']
    .map(path => "export * from './src/" + path + "'").join('\n'), resolveDir:process.cwd() },
  bundle:true, platform:'browser', format:'esm', write:false,
})
const saved = new Map()
Object.defineProperty(globalThis,'localStorage',{value:{
  getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v),
},configurable:true})
saved.set('rankingselect:user', JSON.stringify({
  likes:['u_kth','u_kth_royal_institute_of_technology'],status:{u_kth:'submitted'},checklist:{a:['成绩单']},
  settings:{sortBy:'deadline',language:'zh'},
}))
const core = await import('data:text/javascript;base64,'+Buffer.from(result.outputFiles[0].contents).toString('base64'))
const read = path => JSON.parse(readFileSync('public'+path,'utf8'))
globalThis.fetch = async path=>({ok:true,json:()=>read(path)})
const data = await core.loadData()

test('原始榜单与院校页逐条相符，别名没有隐藏或额外的名次',()=>{
  let checked = 0
  for (const [name,rows] of Object.entries(data.rankings)) {
    assert.equal(rows.length,500)
    const raw = read('/data/rankings/'+name+'.json')
    assert.deepEqual(raw,rows)
    for(const e of rows) {
      const id = data.canonicalById[e.universityId] || e.universityId
      const entry = data.index.byId[id]
      assert.equal(data.index.byId[e.universityId],entry)
      const ranks = entry.ranks.filter(r=>r.source===name)
      assert.equal(ranks.length,1)
      assert.equal(ranks[0].rank,e.rank,id)
      assert.equal(ranks[0].year,e.year)
      checked++
    }
  }
  const count = [...new Set(Object.values(data.index.byId))].reduce((n,entry)=>n+entry.ranks.length,0)
  assert.equal(count,checked)
  assert.equal(checked,2500)
  for(const [a,b] of [['u_university_of_sydney','u_university_of_technology_sydney'],
      ['u_university_of_munich','u_technical_university_of_munich'],['u_université_psl','u_université_paris_dauphine']]) {
    assert.notEqual(data.index.byId[a],data.index.byId[b])
  }
})

test('中文、英文简称和项目词能查到对应内容，未知词不会返回全表',()=>{
  const tum = data.schoolSearch.u_technical_university_of_munich
  assert.ok(core.matches(tum,core.fold('慕尼黑工业大学')))
  assert.ok(core.matches(tum,core.fold('TUM')))
  assert.ok(!core.matches(tum,core.fold('无法匹配的大学')))
  assert.ok(Object.values(data.programSearch).some(search=>core.matches(search,core.fold('KTH 计算机'))))
  for (const word of ['阿尔托 机器学习','奥卢 软件工程','林雪平 计算机','KTH 网络安全','特文特 计算机']) {
    assert.ok(data.uniquePrograms.some(p=>p.materials.length && core.matches(data.programSearch[p.id],core.fold(word))),word)
  }
  assert.ok(data.uniquePrograms.some(p=>p.subjectInferred))
  assert.ok(data.uniquePrograms.some(p=>p.materials.length && p.materialSourceUrl))
})

test('院校身份冲突的旧网址不进入申请入口，正常院校的同域网址不受影响',()=>{
  const schools=read('/data/universities.json')
  for(const [bad,good] of [['u_university_of_newcastle','u_newcastle_university'],
                          ['u_istituto_superiore_sanita','u_university_of_padua']]) {
    if(!schools[bad]?.website || schools[bad].website.replace(/\/$/,'')!==schools[good]?.website.replace(/\/$/,'')) continue
    assert.equal(schools[bad].websiteConflict,true)
    assert.equal(data.unis[bad].website,'')
    assert.equal(data.unis[good].website,schools[good].website)
    for(const p of data.programs.filter(p=>p.universityId===bad)) {
      assert.notEqual(p.sourceUrl,schools[bad].website)
      if(p.sourceConflict) assert.ok(!p.evidenceUrls.includes(schools[bad].website))
    }
  }
})

test('同校首页占位不重复展示，独立校区和不同要求保留',()=>{
  const stub={universityId:'u',campusId:'main',program:'MSc A',cycleId:'27fall',sourceUrl:'https://example.org',
    deadlines:[],materials:[],requirements:{}}
  const unis={u:{website:stub.sourceUrl}}
  const complete={...stub,sourceUrl:stub.sourceUrl+'/course',materialSourceUrl:stub.sourceUrl+'/docs',materials:['简历'],requirementStatus:{language:'required'}}
  const language={...stub,requirementStatus:{language:'required'}}
  const other={...stub,campusId:'west'}
  const requirement={...stub,requirementStatus:{gre:'not_required'}}
  const rolling={...stub,timeline:[{dateType:'rolling'}]}
  const result=core.catalogEntries([stub,language,complete,other,requirement,rolling],unis)
  assert.deepEqual(result,[complete,other,requirement,rolling])
  assert.equal(core.catalogEntries([stub,complete,{...complete,sourceUrl:'https://example.org/other'}],unis).length,3)
})

test('首页项目可凭独立申请证据覆盖别名空目录，方向与有内容的记录不合并',()=>{
  const website='https://en.nagoya-u.ac.jp/'
  const guide='https://example.org/admission.pdf'
  const unis={u_nagoya:{website},u_nagoya_university:{website}}
  const stub={id:'old',universityId:'u_nagoya',campusId:'main',cycleId:'27fall',program:'MSc Physics',
    subject:'General',dept:'Science',sourceUrl:website,evidenceUrls:[website],verified:false,
    deadlines:[],materials:[],requirements:{},requirementStatus:{language:'required'}}
  const course={...stub,id:'new',universityId:'u_nagoya_university',dept:'Graduate School of Science',
    subject:'Physics',evidenceUrls:[website,guide]}
  const records=[
    {...course,materials:['成绩单'],materialSourceUrl:guide},
    {...course,requirements:{academic:'相关专业学士'},requirementSourceUrl:guide},
    {...course,requirements:{ielts:'6.0'},requirementSourceUrls:{language:guide}},
    {...course,timeline:[{event:'application_deadline',dateType:'exact',date:'2027-01-13',sourceUrl:guide}]},
    {...course,fees:[{type:'tuition',amount:'535800',sourceUrl:guide}]},
  ]
  for(const detail of records) {
    assert.deepEqual(core.catalogEntries([stub,detail],unis),[detail])
    assert.deepEqual(core.catalogEntries([detail,stub],unis),[detail])
  }
  const independent=[{...stub,cycleId:'28fall'},{...stub,program:'MSc Physics (Research)'},
    {...stub,subject:'Medical Physics'},{...stub,requirementStatus:{language:'optional'}},
    {...stub,requirements:{ielts:'7.0'}},{...stub,requirementNotes:'仅限本校毕业生'}]
  assert.deepEqual(core.catalogEntries([records[0],stub,...independent],unis),[records[0],...independent])
  // 只有来源链接，或同名项目有多套申请证据，不能确定应当由哪条替代。
  for(const rest of [[course],[{...records[0],materialVerificationStatus:'rejected'}],
    [{...records[4],fees:[{amount:'unknown',sourceUrl:guide}]}],[records[0],records[1]]]) {
    assert.deepEqual(core.catalogEntries([stub,...rest],unis),[stub,...rest])
  }
  for(const p of data.programs) assert.equal(data.byProgramId[p.id],p)
})

test('月、滚动和补件不进入投递倒计时；逐条保留真实来源与状态',()=>{
  for (const p of data.programs) {
    const timeline = p.timeline || []
    const dates = timeline.filter(t => t.verificationStatus!=='rejected' &&
      (['deadline','application_deadline'].includes(t.event) && t.dateType==='exact' ||
        ['deadline','application_deadline','application_window','window','application_period'].includes(t.event) && t.dateType==='range'))
      .map(t => t.dateType === 'range'?t.dateEnd:t.date)
    for(const d of p.deadlines) {
      assert.ok(dates.includes(d.date),p.id)
      assert.ok(Number.isFinite(core.daysUntil(d.date)))
    }
    if(p.materials.length) assert.ok(p.materialSourceUrl,p.id)
  }
  const now = new Date(2026,11,31,23,59)
  assert.equal(core.daysUntil('2026-12-31',now),0)
  assert.equal(core.daysUntil('2027-01-01',now),1)
  const cutoff={date:'2026-12-31',beforeDate:true}
  assert.equal(core.upcoming(cutoff,0),false)
  assert.equal(core.upcoming({date:cutoff.date},0),true)
  assert.equal(core.countdownLabel(0,true),'已截止')
  assert.equal(core.nextDate({deadlines:[cutoff]},now),undefined)
  assert.ok(Number.isNaN(core.daysUntil('2027-02',now)))
  assert.ok(Number.isNaN(core.daysUntil('2027-02-29',now)))
})

test('公开数据、项目详情和日历共用当前周期记录及原始人群',()=>{
  const {quality}=data.dataManifest
  assert.equal(data.programs.length,quality.currentPrograms)
  assert.equal(data.programs.filter(p=>p.materials.length).length,quality.programsWithMaterials)
  assert.equal(data.programs.filter(p=>p.deadlines.length).length,quality.programsWithDeadline)
  assert.ok(!data.programs.some(p=>/^(VPN with MFA|Sitemap$|How To Apply$)/i.test(p.program)))
  const p=data.byProgramId.u_university_of_twente_main_comp_sci
  if (p?.cycleId !== '27fall') return
  assert.deepEqual(p.deadlines.map(d=>[core.groupLabel(d),d.date]),[
    ['非欧盟/欧洲经济区','2027-05-01'],['欧盟/欧洲经济区','2027-07-01'],
  ])
  assert.deepEqual(p.fees.map(f=>f.currency),['EUR','EUR'])
  assert.ok(p.deadlines.every(d=>d.beforeDate))
  assert.equal(core.nextDate(p,new Date(2027,4,1)).date,'2027-07-01')
  assert.equal(core.nextDate(p,new Date(2027,6,1)),undefined)
  const ics=core.calendar([p],data.unis).replaceAll('\r\n ','')
  assert.match(ics,/University of Twente · MSc Computer Science · 非欧盟\/欧洲经济区/)
  assert.match(ics,/此日前提交完整材料/)
  assert.equal(ics.match(/BEGIN:VEVENT/g).length,2)
})

test('身份受限的申请轮次在倒计时和日历中保留具体资格',()=>{
  for (const [rawApplicantGroup,label] of [
    ['us_citizen_or_permanent_resident','美国公民或永久居民'],
    ['eu_eea_or_permanent_residence','欧盟/欧洲经济区、瑞士或符合居留条件者'],
    ['non_eea','非欧洲经济区'],
    ['需英国留学签证者','需英国留学签证者'],
    ['mon_master_m1','Mon Master 硕士一年级申请人'],
    ['non_eu_visa_housing_sis','国际学历、非 EU/EEA、需签证或申请校方住房 · SIS'],
    ['belgian_degree','比利时学历'],
    ['campus_non_eea','到校授课 · 非 EEA 且不居住于 EEA'],
    ['distance_non_eea','远程授课 · 非 EEA 且不居住于 EEA'],
    ['ip_paris_2','IP Paris 第二轮'],
    ['unknown','人群待确认'],
    ['eligible_online_applicants','符合资格的线上申请人'],
    ['Home','本地生'],
    ['Overseas','海外生'],
  ]) {
    const deadline={applicantGroup:'Unknown',rawApplicantGroup,date:'2027-07-07'}
    assert.equal(core.groupLabel(deadline),label)
    assert.equal(core.roundLabel({...deadline,round:label+'，仅第一批'}),label+'，仅第一批')
    assert.equal(core.roundLabel({...deadline,round:'第二批'}),label+' · 第二批')
    const ics=core.calendar([{id:'demo',program:'护理',deadlines:[deadline]}])
    const unfolded=ics.replaceAll('\r\n ','')
    assert.ok(unfolded.match(/^SUMMARY:.+$/m)[0].includes(label))
    assert.ok(unfolded.match(/^UID:.+$/m)[0].includes(encodeURIComponent(rawApplicantGroup)))
  }
})

test('旧收藏合并、保留进度、项目独立收藏与可恢复备份',()=>{
  const id = 'u_kth_royal_institute_of_technology'
  assert.deepEqual(core.getUser().likes,[id])
  assert.equal(core.statusOf('u_kth'),'submitted')
  core.toggleProgram('a')
  const before = core.backup()
  core.toggleMaterial('a','证明')
  core.toggleLike('u_kth')
  assert.ok(!core.isLiked(id))
  assert.deepEqual(core.getUser().savedPrograms,['a'])
  const corrupt = JSON.parse(before)
  corrupt.data.checklist.a = 1
  assert.throws(()=>core.decodeBackup(JSON.stringify(corrupt)))
  assert.deepEqual(core.getUser().likes,[])
  core.restore(core.decodeBackup(before))
  assert.ok(core.isLiked(id))
  assert.deepEqual(core.getUser().checklist.a,['成绩单'])
  assert.ok(core.backup()===before)
})

test('同日不同申请人群的日历事件各自独立，提醒与中文长行可解析',()=>{
  const cal=core.calendar([{id:'demo',program:'硕士项目'.repeat(20),deadlines:['EU','Non-EU'].map(applicantGroup=>({date:'2027-01-15',applicantGroup}))}])
  for(const line of cal.split('\r\n'))assert.ok(Buffer.byteLength(line)<=75)
  const raw=cal.replaceAll('\r\n ','')
  assert.equal(new Set(raw.match(/^UID:.+$/gm)).size,2)
  assert.equal(raw.match(/BEGIN:VALARM/g).length,2)
  assert.ok(raw.includes('硕士项目'.repeat(20)))
  assert.ok(core.csv([['=1+1']]).includes("'=1+1"))
})
