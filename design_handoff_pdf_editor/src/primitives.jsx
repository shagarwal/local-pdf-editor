/* Shared UI primitives */

const primStyles = {
  btn: {
    display: 'inline-flex', alignItems: 'center', gap: 6,
    padding: '7px 12px', borderRadius: 8, fontSize: 13, fontWeight: 500,
    letterSpacing: '-0.005em', transition: 'all 120ms ease',
    border: '1px solid transparent', whiteSpace: 'nowrap',
  },
};

const Button = ({ variant = 'secondary', size = 'md', icon, children, style, ...rest }) => {
  const variants = {
    primary: {
      background: 'var(--ink)', color: 'var(--paper)',
      border: '1px solid var(--ink)',
      boxShadow: '0 1px 0 oklch(1 0 0 / 0.08) inset, 0 1px 2px oklch(0.18 0.01 60 / 0.2)',
    },
    accent: {
      background: 'var(--accent)', color: 'var(--accent-ink)',
      border: '1px solid oklch(0.50 0.17 30)',
      boxShadow: '0 1px 0 oklch(1 0 0 / 0.15) inset, 0 1px 2px oklch(0.40 0.15 30 / 0.3)',
    },
    secondary: {
      background: 'var(--paper)', color: 'var(--ink-2)',
      border: '1px solid var(--rule)',
      boxShadow: 'var(--shadow-sm)',
    },
    ghost: {
      background: 'transparent', color: 'var(--ink-2)',
    },
    danger: {
      background: 'transparent', color: 'oklch(0.55 0.18 25)',
      border: '1px solid transparent',
    },
  };
  const sizes = {
    sm: { padding: '4px 8px', fontSize: 12, borderRadius: 6 },
    md: { padding: '7px 12px', fontSize: 13 },
    lg: { padding: '10px 16px', fontSize: 14 },
  };
  return (
    <button
      {...rest}
      style={{ ...primStyles.btn, ...variants[variant], ...sizes[size], ...style }}
      onMouseEnter={(e) => {
        if (variant === 'secondary') { e.currentTarget.style.background = 'var(--paper-2)'; e.currentTarget.style.borderColor = 'var(--rule-2)'; }
        if (variant === 'ghost')     { e.currentTarget.style.background = 'oklch(0.18 0.01 60 / 0.06)'; }
        if (variant === 'primary')   { e.currentTarget.style.background = 'var(--ink-2)'; }
        if (variant === 'accent')    { e.currentTarget.style.filter = 'brightness(1.05)'; }
        if (variant === 'danger')    { e.currentTarget.style.background = 'oklch(0.55 0.18 25 / 0.08)'; }
      }}
      onMouseLeave={(e) => {
        Object.assign(e.currentTarget.style, variants[variant]);
        e.currentTarget.style.filter = '';
      }}
    >
      {icon}
      {children}
    </button>
  );
};

const IconButton = ({ title, icon, onClick, active, style }) => (
  <button title={title} onClick={onClick}
    style={{
      width: 28, height: 28, display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      borderRadius: 6, color: active ? 'var(--ink)' : 'var(--ink-3)',
      background: active ? 'oklch(0.18 0.01 60 / 0.08)' : 'transparent',
      transition: 'all 120ms ease', ...style,
    }}
    onMouseEnter={(e) => { e.currentTarget.style.background = 'oklch(0.18 0.01 60 / 0.08)'; e.currentTarget.style.color = 'var(--ink)'; }}
    onMouseLeave={(e) => { e.currentTarget.style.background = active ? 'oklch(0.18 0.01 60 / 0.08)' : 'transparent'; e.currentTarget.style.color = active ? 'var(--ink)' : 'var(--ink-3)'; }}
  >{icon}</button>
);

const Kbd = ({ children }) => (
  <span className="mono" style={{
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
    minWidth: 18, height: 18, padding: '0 4px', fontSize: 10.5,
    border: '1px solid var(--rule-2)', borderBottomWidth: 2,
    borderRadius: 4, background: 'var(--paper)', color: 'var(--ink-3)',
  }}>{children}</span>
);

const Label = ({ children, style }) => (
  <div style={{
    fontSize: 11, fontWeight: 500, letterSpacing: '0.04em',
    textTransform: 'uppercase', color: 'var(--ink-3)', ...style,
  }}>{children}</div>
);

/* Text input with subtle styling */
const Input = ({ style, prefix, suffix, ...rest }) => (
  <div style={{
    display: 'flex', alignItems: 'center',
    background: 'var(--paper)', border: '1px solid var(--rule)',
    borderRadius: 8, transition: 'all 120ms ease',
    boxShadow: 'var(--shadow-sm)',
    ...style,
  }}
    onFocus={(e) => { e.currentTarget.style.borderColor = 'var(--ink-3)'; e.currentTarget.style.boxShadow = '0 0 0 3px oklch(0.18 0.01 60 / 0.08)'; }}
    onBlur={(e) => { e.currentTarget.style.borderColor = 'var(--rule)'; e.currentTarget.style.boxShadow = 'var(--shadow-sm)'; }}
  >
    {prefix && <div style={{ paddingLeft: 10, color: 'var(--ink-4)', display: 'flex' }}>{prefix}</div>}
    <input {...rest} style={{
      flex: 1, border: 'none', background: 'transparent',
      padding: '8px 12px', fontSize: 13, color: 'var(--ink)',
    }} />
    {suffix}
  </div>
);

/* A subtle single-letter PDF thumbnail placeholder with page count */
const PdfThumb = ({ pages = 1, size = 40, tone = 'warm' }) => {
  const toneColors = {
    warm: ['oklch(0.96 0.03 70)', 'oklch(0.88 0.06 60)'],
    cool: ['oklch(0.96 0.02 220)', 'oklch(0.85 0.05 220)'],
    moss: ['oklch(0.95 0.03 150)', 'oklch(0.82 0.06 150)'],
    plum: ['oklch(0.95 0.03 330)', 'oklch(0.82 0.06 330)'],
  };
  const [bg, fg] = toneColors[tone] || toneColors.warm;
  return (
    <div style={{
      width: size, height: size * 1.28, borderRadius: 4,
      background: bg, position: 'relative', flexShrink: 0,
      boxShadow: '0 1px 0 oklch(0.2 0.01 60 / 0.08), 0 1px 3px oklch(0.2 0.01 60 / 0.08)',
      overflow: 'hidden',
    }}>
      <div style={{ position: 'absolute', top: 0, right: 0, width: 10, height: 10,
        background: `linear-gradient(225deg, transparent 50%, ${fg} 50%)` }} />
      <div style={{ position: 'absolute', inset: 6, display: 'flex', flexDirection: 'column', gap: 2 }}>
        <div style={{ height: 2, background: fg, opacity: 0.6, borderRadius: 1, width: '70%' }} />
        <div style={{ height: 2, background: fg, opacity: 0.4, borderRadius: 1, width: '90%' }} />
        <div style={{ height: 2, background: fg, opacity: 0.4, borderRadius: 1, width: '85%' }} />
        <div style={{ height: 2, background: fg, opacity: 0.4, borderRadius: 1, width: '60%' }} />
      </div>
    </div>
  );
};

/* Small 'PDF' badge */
const PdfBadge = ({ children = 'PDF' }) => (
  <span className="mono" style={{
    fontSize: 9.5, fontWeight: 600, letterSpacing: '0.06em',
    padding: '1.5px 5px', borderRadius: 3,
    background: 'oklch(0.55 0.17 30 / 0.10)', color: 'oklch(0.48 0.18 30)',
  }}>{children}</span>
);

Object.assign(window, { Button, IconButton, Kbd, Label, Input, PdfThumb, PdfBadge });
