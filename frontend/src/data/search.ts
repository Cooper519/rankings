import type { Program, University } from '../types'

// 关键词只服务于搜索。院校身份由 raw 别名表决定，不能由简称或译名合并。
const aliases: Record<string, string> = {
  u_technical_university_of_munich: '慕尼黑工业大学 慕工大 TUM TU Munich',
  u_university_of_munich: '慕尼黑大学 LMU',
  u_massachusetts_institute_of_technology: '麻省理工学院 MIT',
  u_imperial_college_london: '帝国理工学院 IC',
  u_stanford_university: '斯坦福大学',
  u_harvard_university: '哈佛大学',
  u_university_of_cambridge: '剑桥大学',
  u_university_of_oxford: '牛津大学',
  u_california_institute_of_technology: '加州理工学院 Caltech',
  u_eth_zurich: '苏黎世联邦理工学院 苏黎世理工 ETHZ',
  u_ucl: '伦敦大学学院 University College London',
  u_national_university_of_singapore: '新加坡国立大学 新国立 NUS',
  u_nanyang_technological_university: '南洋理工大学 NTU',
  u_university_of_hong_kong: '香港大学 港大 HKU',
  u_the_chinese_university_of_hong_kong: '香港中文大学 港中文 CUHK',
  u_the_hong_kong_university_of_science_and_technology: '香港科技大学 港科大 HKUST',
  u_peking_university: '北京大学 北大 PKU',
  u_tsinghua_university: '清华大学 THU',
  u_fudan_university: '复旦大学',
  u_shanghai_jiao_tong_university: '上海交通大学 上交 SJTU',
  u_university_of_pennsylvania: '宾夕法尼亚大学 宾大 UPenn',
  u_yale_university: '耶鲁大学',
  u_cornell_university: '康奈尔大学',
  u_university_of_california_berkeley: '加州大学伯克利分校 UCB',
  u_epfl: '洛桑联邦理工学院',
  u_university_of_sydney: '悉尼大学',
  u_university_of_technology_sydney: '悉尼科技大学 UTS',
  u_the_university_of_queensland: '昆士兰大学 UQ',
  u_queensland_university_of_technology: '昆士兰科技大学 QUT',
  u_university_of_york: '英国约克大学',
  u_york_university: '加拿大约克大学',
  u_university_of_vienna: '维也纳大学',
  u_medical_university_of_vienna: '维也纳医科大学',
  u_tu_wien: '维也纳工业大学 TU Vienna',
  u_technical_university_of_berlin: '柏林工业大学 TU Berlin',
  u_humboldt_university_of_berlin: '柏林洪堡大学 HU Berlin',
  u_karlsruhe_institute_of_technology: '卡尔斯鲁厄理工学院 KIT',
  u_university_of_melbourne: '墨尔本大学',
  u_university_of_toronto: '多伦多大学',
  u_delft_university_of_technology: '代尔夫特理工大学 TU Delft TUD',
  u_eindhoven_university_of_technology: '埃因霍温理工大学 TU Eindhoven TU/e',
  u_university_of_twente: '特文特大学 特温特大学 Twente',
  u_leiden_university: '莱顿大学',
  u_politecnico_di_milano: '米兰理工大学 Polimi',
  u_university_of_bologna: '博洛尼亚大学',
  u_rwth_aachen_university: '亚琛工业大学 RWTH',
  u_ku_leuven: '鲁汶大学 荷语鲁汶大学',
  u_university_of_amsterdam: '阿姆斯特丹大学 UvA',
  u_kth_royal_institute_of_technology: '瑞典皇家理工学院 皇家理工大学 KTH',
  u_chalmers_university_of_technology: '查尔姆斯理工大学',
  u_lund_university: '隆德大学',
  u_uppsala_university: '乌普萨拉大学',
  u_stockholm_university: '斯德哥尔摩大学',
  u_university_of_copenhagen: '哥本哈根大学',
  u_technical_university_of_denmark: '丹麦技术大学 丹麦理工大学 DTU',
  u_aarhus_university: '奥胡斯大学',
  u_aalborg_university: '奥尔堡大学',
  u_university_of_gothenburg: '哥德堡大学',
  u_linköping_university: '林雪平大学 LiU',
  u_university_of_oulu: '奥卢大学',
  u_university_of_helsinki: '赫尔辛基大学',
  u_aalto_university: '阿尔托大学 Aalto',
  u_tampere_university: '坦佩雷大学',
  u_university_of_oslo: '奥斯陆大学',
  u_university_of_zurich: '苏黎世大学 UZH',
  u_heidelberg_university: '海德堡大学',
  u_university_of_bonn: '波恩大学',
  u_university_of_edinburgh: '爱丁堡大学',
  u_university_of_glasgow: '格拉斯哥大学',
  u_university_of_warwick: '华威大学',
  u_university_of_bristol: '布里斯托大学',
  u_london_school_of_economics_and_political_science: '伦敦政治经济学院 伦敦政经 LSE',
  u_university_of_manchester: '曼彻斯特大学 曼大',
  u_the_university_of_tokyo: '东京大学 东大',
  u_kyoto_university: '京都大学',
  u_seoul_national_university: '首尔大学 SNU',
}

const countries: Record<string, string> = {
  Germany:'德国', Sweden:'瑞典', Austria:'奥地利', Netherlands:'荷兰', Denmark:'丹麦', Finland:'芬兰',
  Norway:'挪威', Switzerland:'瑞士', France:'法国', Belgium:'比利时', Italy:'意大利', Spain:'西班牙',
  'United States':'美国 USA', 'United Kingdom':'英国 UK', Ireland:'爱尔兰', Canada:'加拿大',
  Singapore:'新加坡', Australia:'澳大利亚 澳洲', China:'中国', 'Hong Kong':'香港', Japan:'日本',
  'Korea, South':'韩国', 'New Zealand':'新西兰', Taiwan:'台湾', India:'印度', Portugal:'葡萄牙',
}

// 只用明确的项目名称关键词提供筛选标签，保留未分类并区别于校方学科。
const fields: [string,string,RegExp][] = [
  ['Artificial Intelligence','人工智能 机器学习 AI ML',/\b(artificial intelligence|machine learning|deep learning|ai)\b/i],
  ['Data Science','数据科学 大数据 DS',/\b(data science|data analytics|big data|data engineering)\b/i],
  ['Computer Science','计算机科学 计算机 CS',/\b(computer science|computing|informatics|information technology|computer systems)\b/i],
  ['Computer Engineering','计算机工程 嵌入式',/\b(computer engineering|embedded systems)\b/i],
  ['Software Engineering','软件工程 软件开发',/\bsoftware engineering\b/i],
  ['Cybersecurity','网络安全 信息安全',/\b(cyber ?security|information security)\b/i],
  ['Electrical Engineering','电气工程 电子工程 EE',/\b(electrical|electronic) engineering\b/i],
  ['Mechanical Engineering','机械工程',/\bmechanical engineering\b/i],
  ['Biomedical Engineering','生物医学工程',/\bbiomedical engineering\b/i],
  ['Aerospace Engineering','航空航天工程',/\baerospace engineering\b/i],
  ['Civil Engineering','土木工程',/\bcivil engineering\b/i],
  ['Industrial Engineering','工业工程',/\bindustrial engineering\b/i],
  ['Environmental Engineering','环境工程',/\benvironmental engineering\b/i],
  ['Engineering','工程 工学',/\b(engineering|robotics|mechatronics|electronics|telecommunications)\b/i],
  ['Business','商科 商业',/\b(business|management|finance|accounting|marketing|mba)\b/i],
  ['Mathematics','数学 统计学',/\b(mathematics|statistics|mathematical)\b/i],
  ['Natural Sciences','自然科学 物理 化学 生物',/\b(physics|chemistry|biology|geology|biochemistry|biotechnology)\b/i],
  ['Economics','经济学',/\beconomics\b/i],
  ['Architecture','建筑学',/\barchitecture\b/i],
  ['Law','法律 法学',/\b(law|llm)\b/i],
  ['Health Sciences','健康 医学',/\b(medicine|public health|nursing|pharmacy)\b/i],
]
const terms: Record<string,string> = {
  finance:'金融', accounting:'会计', marketing:'市场营销', management:'管理', statistics:'统计学',
  forestry:'林业', sociology:'社会学', philosophy:'哲学', 'political science':'政治学',
  'gender studies':'性别研究', 'food science':'食品科学', 'english studies':'英语研究',
}
export function classify(p: Program): Program {
  if (p.subject && p.subject !== 'General') return p
  const field = fields.find(([, ,re]) => re.test(p.program))
  return field ? { ...p, subject: field[0], subjectInferred: true } : p
}

export function fold(text: string) {
  return text.normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()
}

export function schoolWords(u: University, canonical: string) {
  return fold([u.name.en, u.name.zh, aliases[canonical], u.country, countries[u.country], u.region].join(' '))
}

export function programWords(p: Program) {
  // 保留校方学科；跨学科项目也可以按名称中的其他方向检索。
  const fieldsFound = fields.filter(([name,,re]) => name === p.subject || re.test(p.program))
    .map(([,keywords]) => keywords)
  const topic = fold(p.program+' '+p.subject)
  const termsFound = Object.entries(terms).filter(([term]) => topic.includes(term)).map(([,zh]) => zh)
  const req = Object.entries(p.requirements).filter(([,v]) => v).flat()
  return fold([p.program, p.dept, p.subject, ...fieldsFound, ...termsFound, ...req, ...p.materials].join(' '))
}

export function matches(haystack: string, needle: string) {
  return !needle || needle.split(' ').every(word =>
    /^[a-z]{1,3}$/.test(word) ? (' '+haystack+' ').includes(' '+word+' ') : haystack.includes(word))
}
