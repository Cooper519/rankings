import { NavLink, useLocation } from 'react-router-dom'
import { Heart } from 'lucide-react'
import { useUser } from '../store/likes'

const links = [['/', '选校'], ['/ranking','榜单'], ['/programs','硕士项目'], ['/compare','对比'], ['/me','申请看板'], ['/data-status','数据状态']]

export default function Nav() {
  const user = useUser()
  const {pathname} = useLocation()
  return <header className="nav"><div className="wrap">
    <NavLink to="/" className="nav-brand"><span className="mark">R</span>RankingSelect</NavLink>
    <nav className="nav-links" aria-label="主导航">{links.map(([to,label]) =>
      <NavLink key={to} to={to} end={to === '/'} className={({isActive}) =>
        isActive || (to === '/programs' && pathname.startsWith('/program/')) ? 'active' : ''}>{label}</NavLink>)}</nav>
    <NavLink className="favorites" to="/me" aria-label="查看我的收藏">
      <Heart size={16}/> {user.likes.length + user.savedPrograms.length}
    </NavLink>
  </div></header>
}
