/* Extract Pages view */

const exStyles = {
  pageCell: {
    position: 'relative', aspectRatio: '0.77',
    background: 'white', borderRadius: 4,
    boxShadow: '0 1px 0 oklch(0.2 0.01 60 / 0.04), 0 2px 8px -2px oklch(0.2 0.01 60 / 0.08)',
    cursor: 'pointer', transition: 'all 150ms ease',
    display: 'flex', flexDirection: 'column', overflow: 'hidden',
    border: '2px solid transparent',
  },
};

function PdfPageMini({ pageNum, selected, onClick, onShiftClick }) {
  const lines = [0.7, 0.92, 0.85, 0.6, 0.9, 0.75, 0.88, 0.5];
  const [hover, setHover] = React.useState(false);
  return (
    <div
      onClick={(e) => e.shiftKey ? onShiftClick() : onClick()}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        ...exStyles.pageCell,
        borderColor: selected ? 'var(--accent)' : 'transparent',
        transform: hover && !selected ? 'translateY(-1px)' : 'none',
        boxShadow: selected
          ? '0 0 0 1px var(--accent), 0 4px 12px -4px oklch(0.55 0.17 30 / 0.3)'
          : exStyles.pageCell.boxShadow,
      }}
    >
      <div style={{ flex: 1, padding: '10% 8% 6%', display: 'flex', flexDirection: 'column', gap: 3 }}>
        {lines.map((w, i) => (
          <div key={i} style={{
            height: 1.8, borderRadius: 1, width: `${w * 100}%`,
            background: selected ? 'oklch(0.7 0.08 30)' : 'oklch(0.82 0.005 80)',
          }} />
        ))}
        <div style={{ height: '14%', marginTop: 4,
          background: selected ? 'oklch(0.9 0.05 30)' : 'oklch(0.94 0.005 80)', borderRadius: 2 }} />
        {[0.8, 0.7, 0.9].map((w, i) => (
          <div key={i} style={{
            height: 1.8, borderRadius: 1, width: `${w * 100}%`,
            background: selected ? 'oklch(0.7 0.08 30)' : 'oklch(0.82 0.005 80)',
          }} />
        ))}
      </div>
      <div className="mono" style={{
        padding: '4px 6px', fontSize: 10, color: 'var(--ink-4)',
        display: 'flex', justifyContent: 'space-between', borderTop: '1px solid var(--paper-3)',
        background: selected ? 'oklch(0.58 0.17 30 / 0.04)' : 'var(--paper)',
      }}>
        <span>{String(pageNum).padStart(2, '0')}</span>
        {selected && <span style={{ color: 'var(--accent)' }}>✓</span>}
      </div>
    </div>
  );
}

function ViewExtract() {
  const TOTAL = 24;
  const [file, setFile] = React.useState({ name: 'Q4-Investor-Report-2025.pdf', pages: TOTAL, size: '3.2 MB' });
  const [selected, setSelected] = React.useState(new Set([0, 2, 4, 5, 6, 7]));
  const [rangeText, setRangeText] = React.useState('1, 3, 5-8');
  const [lastClicked, setLastClicked] = React.useState(0);
  const [fileName, setFileName] = React.useState('Q4-Investor-Report-Excerpt.pdf');

  // Parse range text → selection
  const parseRanges = (text) => {
    const set = new Set();
    text.split(',').forEach((part) => {
      const p = part.trim();
      if (!p) return;
      if (p.includes('-')) {
        const [a, b] = p.split('-').map((n) => parseInt(n, 10));
        if (!isNaN(a) && !isNaN(b)) for (let i = Math.min(a,b); i <= Math.max(a,b); i++) set.add(i - 1);
      } else {
        const n = parseInt(p, 10);
        if (!isNaN(n)) set.add(n - 1);
      }
    });
    return set;
  };

  const updateFromText = (text) => {
    setRangeText(text);
    setSelected(parseRanges(text));
  };

  const togglePage = (i) => {
    const next = new Set(selected);
    next.has(i) ? next.delete(i) : next.add(i);
    setSelected(next);
    setLastClicked(i);
    setRangeText(setToRange(next));
  };

  const shiftSelect = (i) => {
    const next = new Set(selected);
    const [a, b] = [Math.min(lastClicked, i), Math.max(lastClicked, i)];
    for (let k = a; k <= b; k++) next.add(k);
    setSelected(next);
    setRangeText(setToRange(next));
  };

  const setToRange = (set) => {
    const sorted = [...set].map((n) => n + 1).sort((a, b) => a - b);
    if (!sorted.length) return '';
    const out = [];
    let start = sorted[0], prev = sorted[0];
    for (let i = 1; i <= sorted.length; i++) {
      if (sorted[i] === prev + 1) { prev = sorted[i]; continue; }
      out.push(start === prev ? `${start}` : `${start}-${prev}`);
      start = sorted[i]; prev = sorted[i];
    }
    return out.join(', ');
  };

  const selectAll = () => { const s = new Set(); for (let i=0;i<TOTAL;i++) s.add(i); setSelected(s); setRangeText(`1-${TOTAL}`); };
  const clearSel = () => { setSelected(new Set()); setRangeText(''); };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <ToolHeader
        title="Extract Pages"
        subtitle="Pull specific pages from a PDF and save them as a new file."
        eyebrow="Tool"
      />

      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        {/* Main canvas — page grid */}
        <div style={{ flex: 1, overflow: 'auto', padding: '0 40px 28px' }}>
          {/* Source file card */}
          <div style={{
            background: 'var(--paper)', border: '1px solid var(--rule)',
            borderRadius: 12, padding: 14, display: 'flex', alignItems: 'center', gap: 14,
            boxShadow: 'var(--shadow-sm)',
          }}>
            <PdfThumb size={42} tone="warm" />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 2 }}>
                <PdfBadge />
                <div style={{ fontSize: 14, fontWeight: 550, letterSpacing: '-0.01em' }}>{file.name}</div>
              </div>
              <div className="mono" style={{ fontSize: 11, color: 'var(--ink-4)', display: 'flex', gap: 10 }}>
                <span>{file.pages} pages</span>
                <span>·</span>
                <span>{file.size}</span>
                <span>·</span>
                <span>Opened 2m ago</span>
              </div>
            </div>
            <Button variant="ghost" size="sm" icon={<IconX size={13} />}>Replace</Button>
          </div>

          {/* Selection toolbar */}
          <div style={{
            marginTop: 22, marginBottom: 14,
            display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
          }}>
            <div>
              <div className="serif" style={{ fontSize: 24, fontStyle: 'italic', color: 'var(--ink)' }}>
                Select the pages to keep
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--ink-3)', marginTop: 2 }}>
                Click to toggle · Shift-click for a range · or type a pattern on the right.
              </div>
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              <Button variant="ghost" size="sm" onClick={selectAll}>Select all</Button>
              <Button variant="ghost" size="sm" onClick={clearSel}>Clear</Button>
            </div>
          </div>

          {/* Page grid */}
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(112px, 1fr))',
            gap: 14,
          }}>
            {Array.from({ length: TOTAL }, (_, i) => (
              <PdfPageMini key={i} pageNum={i + 1} selected={selected.has(i)}
                onClick={() => togglePage(i)} onShiftClick={() => shiftSelect(i)} />
            ))}
          </div>
        </div>

        {/* Right rail — pattern + save */}
        <div style={{
          width: 320, flexShrink: 0, borderLeft: '1px solid var(--rule)',
          background: 'var(--paper)', overflow: 'auto',
          display: 'flex', flexDirection: 'column',
        }}>
          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Selection pattern</Label>
            <div style={{ marginTop: 8 }}>
              <Input
                value={rangeText}
                onChange={(e) => updateFromText(e.target.value)}
                placeholder="e.g. 1, 3, 5-8"
              />
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--ink-4)', marginTop: 8, lineHeight: 1.5 }}>
              Separate with commas. Use a hyphen for ranges.
              <div style={{ marginTop: 6, display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                {['1, 3, 5', '2-10', '1, 4-6, 12'].map((p) => (
                  <button key={p}
                    onClick={() => updateFromText(p)}
                    className="mono"
                    style={{
                      fontSize: 11, padding: '2px 7px', borderRadius: 4,
                      background: 'var(--paper-2)', border: '1px solid var(--rule)',
                      color: 'var(--ink-3)', cursor: 'pointer',
                    }}>{p}</button>
                ))}
              </div>
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Summary</Label>
            <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Stat label="Pages selected" value={selected.size} total={TOTAL} />
              <Stat label="Est. output size" value={`${(selected.size * 0.13).toFixed(1)} MB`} />
              <Stat label="Est. processing" value="< 1s" />
            </div>
          </div>

          <div style={{ padding: 24, flex: 1 }}>
            <Label>Save as</Label>
            <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Input
                prefix={<IconFile size={14} />}
                value={fileName} onChange={(e) => setFileName(e.target.value)}
              />
              <Input
                prefix={<IconFolder size={14} />}
                value="~/Documents/Reports/"
                readOnly
                suffix={<button style={{
                  padding: '6px 10px', fontSize: 12, color: 'var(--ink-3)',
                  background: 'transparent', cursor: 'pointer', borderLeft: '1px solid var(--rule)',
                }}>Browse</button>}
              />
            </div>
          </div>

          <div style={{
            padding: 20, borderTop: '1px solid var(--rule)', background: 'var(--paper-2)',
            display: 'flex', gap: 8,
          }}>
            <Button variant="ghost" style={{ flex: 1 }}>Cancel</Button>
            <Button variant="accent" size="md" style={{ flex: 2, justifyContent: 'center' }}
              icon={<IconExtract size={14} />}>
              Extract {selected.size} page{selected.size === 1 ? '' : 's'}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

/* Shared header used across views */
function ToolHeader({ title, subtitle, eyebrow, right }) {
  return (
    <div style={{
      padding: '24px 40px 22px', borderBottom: '1px solid var(--rule)',
      display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 20,
    }}>
      <div>
        {eyebrow && <Label style={{ marginBottom: 6 }}>{eyebrow}</Label>}
        <h1 style={{ margin: 0, fontSize: 22, fontWeight: 600, letterSpacing: '-0.02em' }}>{title}</h1>
        <div style={{ marginTop: 4, color: 'var(--ink-3)', fontSize: 13, maxWidth: 640 }}>{subtitle}</div>
      </div>
      {right}
    </div>
  );
}

function Stat({ label, value, total }) {
  return (
    <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between' }}>
      <span style={{ fontSize: 12.5, color: 'var(--ink-3)' }}>{label}</span>
      <span className="mono" style={{ fontSize: 12.5, color: 'var(--ink)', fontWeight: 500 }}>
        {value}{total !== undefined && <span style={{ color: 'var(--ink-4)' }}> / {total}</span>}
      </span>
    </div>
  );
}

Object.assign(window, { ViewExtract, ToolHeader, Stat });
