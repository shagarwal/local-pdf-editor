/* Left sidebar with tool switcher */

const sbStyles = {
  root: {
    width: 240, height: '100%', flexShrink: 0,
    background: 'var(--sidebar)', color: 'var(--sidebar-ink)',
    display: 'flex', flexDirection: 'column',
    borderRight: '1px solid oklch(0 0 0 / 0.2)',
  },
  brand: {
    padding: '18px 20px 14px',
    display: 'flex', alignItems: 'center', gap: 10,
  },
  brandLogo: {
    width: 26, height: 26, borderRadius: 7,
    background: 'linear-gradient(145deg, var(--accent), oklch(0.48 0.14 30))',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    color: 'var(--accent-ink)', fontWeight: 600, fontSize: 14,
    letterSpacing: '-0.03em',
    boxShadow: '0 1px 0 oklch(1 0 0 / 0.2) inset',
  },
  brandName: { fontSize: 14, fontWeight: 600, letterSpacing: '-0.01em', color: 'oklch(0.96 0.005 80)' },
  brandPlan: { fontSize: 10.5, color: 'var(--sidebar-mute)', letterSpacing: '0.04em', textTransform: 'uppercase' },
  section: { padding: '6px 12px' },
  sectionLabel: {
    fontSize: 10.5, fontWeight: 500, letterSpacing: '0.06em',
    textTransform: 'uppercase', color: 'var(--sidebar-mute)',
    padding: '14px 10px 6px',
  },
  navItem: {
    display: 'flex', alignItems: 'center', gap: 10,
    padding: '7px 10px', borderRadius: 7, cursor: 'pointer',
    color: 'var(--sidebar-ink)', fontSize: 13, fontWeight: 450,
    transition: 'all 120ms ease', width: '100%', textAlign: 'left',
    position: 'relative',
  },
};

const TOOLS = [
  { id: 'extract',  label: 'Extract Pages',  icon: IconExtract, desc: 'Pull pages from a PDF' },
  { id: 'combine',  label: 'Combine PDFs',   icon: IconCombine, desc: 'Merge files together' },
  { id: 'custom',   label: 'Custom Combine', icon: IconCustom,  desc: 'Rearrange page-by-page' },
  { id: 'convert',  label: 'Convert to PDF', icon: IconConvert, desc: 'Images & docs → PDF' },
];

function NavItem({ tool, active, onClick }) {
  const [hover, setHover] = React.useState(false);
  const Ic = tool.icon;
  return (
    <button
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        ...sbStyles.navItem,
        background: active ? 'oklch(1 0 0 / 0.08)' : hover ? 'oklch(1 0 0 / 0.04)' : 'transparent',
        color: active ? 'oklch(0.98 0.005 80)' : 'var(--sidebar-ink)',
      }}
    >
      {active && <div style={{
        position: 'absolute', left: -12, top: 6, bottom: 6, width: 2,
        background: 'var(--accent)', borderRadius: 2,
      }} />}
      <Ic size={16} sw={1.5} style={{ opacity: active ? 1 : 0.75 }} />
      <span style={{ flex: 1 }}>{tool.label}</span>
    </button>
  );
}

function Sidebar({ active, setActive, recent }) {
  return (
    <aside style={sbStyles.root}>
      <div style={sbStyles.brand}>
        <div style={sbStyles.brandLogo}>ƒ</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={sbStyles.brandName}>Folio</div>
          <div style={sbStyles.brandPlan}>PDF Workshop</div>
        </div>
        <IconButton icon={<IconSettings size={15} />} style={{ color: 'var(--sidebar-mute)' }} />
      </div>

      <div style={{ padding: '0 20px 10px' }}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 8,
          padding: '6px 9px', background: 'oklch(0 0 0 / 0.25)',
          border: '1px solid oklch(1 0 0 / 0.06)',
          borderRadius: 7, color: 'var(--sidebar-mute)',
        }}>
          <IconSearch size={14} />
          <span style={{ fontSize: 12.5, flex: 1 }}>Search tools, files…</span>
          <Kbd>⌘K</Kbd>
        </div>
      </div>

      <div style={sbStyles.sectionLabel}>Tools</div>
      <div style={sbStyles.section}>
        {TOOLS.map((t) => (
          <NavItem key={t.id} tool={t} active={active === t.id} onClick={() => setActive(t.id)} />
        ))}
      </div>

      <div style={sbStyles.sectionLabel}>Recent</div>
      <div style={{ ...sbStyles.section, flex: 1, overflow: 'auto' }}>
        {recent.map((r, i) => (
          <div key={i} style={{
            display: 'flex', alignItems: 'center', gap: 10,
            padding: '6px 10px', borderRadius: 7, cursor: 'pointer',
            fontSize: 12.5, color: 'var(--sidebar-mute)',
            transition: 'background 120ms',
          }}
            onMouseEnter={(e) => e.currentTarget.style.background = 'oklch(1 0 0 / 0.04)'}
            onMouseLeave={(e) => e.currentTarget.style.background = 'transparent'}
          >
            <IconFile size={13} />
            <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.name}</span>
            <span className="mono" style={{ fontSize: 10.5, opacity: 0.6 }}>{r.time}</span>
          </div>
        ))}
      </div>

      <div style={{ padding: '14px 20px', borderTop: '1px solid oklch(1 0 0 / 0.06)', display: 'flex', alignItems: 'center', gap: 10 }}>
        <div style={{
          width: 26, height: 26, borderRadius: '50%',
          background: 'linear-gradient(145deg, oklch(0.7 0.1 200), oklch(0.5 0.1 250))',
          color: 'white', display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: 11, fontWeight: 600,
        }}>AG</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 12.5, fontWeight: 500, color: 'oklch(0.96 0.005 80)' }}>Alex Gardner</div>
          <div style={{ fontSize: 11, color: 'var(--sidebar-mute)' }}>Local workspace</div>
        </div>
        <IconChevronDown size={14} style={{ color: 'var(--sidebar-mute)' }} />
      </div>
    </aside>
  );
}

Object.assign(window, { Sidebar, TOOLS });
