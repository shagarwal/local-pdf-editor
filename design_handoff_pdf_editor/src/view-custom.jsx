/* Custom Combine — page-by-page thumbnail canvas */

function ViewCustom() {
  const [pages, setPages] = React.useState(() => [
    ...Array.from({ length: 6 }, (_, i) => ({ id: `a-${i}`, src: 'Cover-Letter.pdf', page: i+1, rot: 0, tone: 'warm' })),
    ...Array.from({ length: 8 }, (_, i) => ({ id: `b-${i}`, src: 'Chapter-01.pdf',  page: i+1, rot: 0, tone: 'moss' })),
    ...Array.from({ length: 4 }, (_, i) => ({ id: `c-${i}`, src: 'Appendix.pdf',    page: i+1, rot: 0, tone: 'cool' })),
  ]);
  const [selectedIds, setSelectedIds] = React.useState(new Set());
  const [dragOverIdx, setDragOverIdx] = React.useState(null);
  const dragIdxRef = React.useRef(null);
  const [fileName, setFileName] = React.useState('Custom-Document.pdf');

  const sources = React.useMemo(() => {
    const map = new Map();
    pages.forEach((p) => {
      if (!map.has(p.src)) map.set(p.src, { count: 0, tone: p.tone });
      map.get(p.src).count += 1;
    });
    return [...map.entries()].map(([name, v]) => ({ name, ...v }));
  }, [pages]);

  const togglePage = (id, e) => {
    const next = new Set(selectedIds);
    if (e.metaKey || e.ctrlKey) {
      next.has(id) ? next.delete(id) : next.add(id);
    } else {
      if (next.has(id) && next.size === 1) next.clear();
      else { next.clear(); next.add(id); }
    }
    setSelectedIds(next);
  };

  const rotate = (id) => setPages((ps) => ps.map((p) => p.id === id ? { ...p, rot: (p.rot + 90) % 360 } : p));
  const duplicate = (id) => {
    const idx = pages.findIndex((p) => p.id === id);
    if (idx < 0) return;
    const src = pages[idx];
    const next = [...pages];
    next.splice(idx + 1, 0, { ...src, id: `${src.id}-dup-${Date.now()}` });
    setPages(next);
  };
  const removePage = (id) => setPages((ps) => ps.filter((p) => p.id !== id));
  const removeSelected = () => { setPages((ps) => ps.filter((p) => !selectedIds.has(p.id))); setSelectedIds(new Set()); };
  const rotateSelected = () => setPages((ps) => ps.map((p) => selectedIds.has(p.id) ? { ...p, rot: (p.rot + 90) % 360 } : p));

  const onDragStart = (idx) => { dragIdxRef.current = idx; };
  const onDragOver = (e, idx) => { e.preventDefault(); setDragOverIdx(idx); };
  const onDrop = (idx) => {
    const from = dragIdxRef.current;
    if (from == null || from === idx) { setDragOverIdx(null); return; }
    const next = [...pages];
    const [moved] = next.splice(from, 1);
    next.splice(from < idx ? idx - 1 : idx, 0, moved);
    setPages(next);
    setDragOverIdx(null);
    dragIdxRef.current = null;
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <ToolHeader
        title="Custom Combine"
        subtitle="Build a PDF page-by-page. Drag to reorder, rotate, duplicate, or remove any page."
        eyebrow="Tool"
        right={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12, color: 'var(--ink-3)' }}>
            <Kbd>⌘</Kbd><span>click to multi-select</span>
            <span style={{ margin: '0 6px', color: 'var(--ink-4)' }}>·</span>
            <Kbd>R</Kbd><span>rotate</span>
          </div>
        }
      />

      {/* Toolbar */}
      <div style={{
        padding: '10px 40px', borderBottom: '1px solid var(--rule)',
        display: 'flex', alignItems: 'center', gap: 8,
        background: 'var(--paper)',
      }}>
        <Button variant="secondary" size="sm" icon={<IconPlus size={13} />}>Add PDFs</Button>
        <div style={{ width: 1, height: 20, background: 'var(--rule)', margin: '0 4px' }} />
        <Button variant="ghost" size="sm" icon={<IconRotate size={13} />}
          onClick={rotateSelected} style={{ opacity: selectedIds.size ? 1 : 0.4 }}>Rotate</Button>
        <Button variant="ghost" size="sm" icon={<IconDuplicate size={13} />}
          onClick={() => selectedIds.forEach((id) => duplicate(id))}
          style={{ opacity: selectedIds.size ? 1 : 0.4 }}>Duplicate</Button>
        <Button variant="danger" size="sm" icon={<IconTrash size={13} />}
          onClick={removeSelected} style={{ opacity: selectedIds.size ? 1 : 0.4 }}>Remove</Button>
        <div style={{ flex: 1 }} />
        <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>
          {selectedIds.size > 0 && <span><b style={{ color: 'var(--ink)' }}>{selectedIds.size}</b> selected · </span>}
          <span className="mono">{pages.length}</span> pages
        </div>
      </div>

      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        {/* Left rail — source files */}
        <div style={{ width: 220, flexShrink: 0, borderRight: '1px solid var(--rule)',
          background: 'var(--paper)', padding: 20, overflow: 'auto' }}>
          <Label>Sources</Label>
          <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 4 }}>
            {sources.map((s) => (
              <div key={s.name} style={{
                display: 'flex', alignItems: 'center', gap: 10,
                padding: '8px 8px', borderRadius: 7, cursor: 'pointer',
                transition: 'background 120ms',
              }}
                onMouseEnter={(e) => e.currentTarget.style.background = 'var(--paper-2)'}
                onMouseLeave={(e) => e.currentTarget.style.background = 'transparent'}
              >
                <PdfThumb size={24} tone={s.tone} />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: 12.5, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</div>
                  <div className="mono" style={{ fontSize: 10.5, color: 'var(--ink-4)' }}>{s.count} pages in use</div>
                </div>
              </div>
            ))}
            <button style={{
              marginTop: 6, padding: '10px', borderRadius: 8,
              border: '1.5px dashed var(--rule-2)', background: 'transparent',
              color: 'var(--ink-3)', fontSize: 12, cursor: 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
            }}>
              <IconPlus size={13} /> Add another PDF
            </button>
          </div>

          <div style={{ marginTop: 26 }}>
            <Label>Tips</Label>
            <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 8,
              fontSize: 12, color: 'var(--ink-3)', lineHeight: 1.5 }}>
              <div>Drag any thumbnail to reorder.</div>
              <div>Hold <Kbd>⌘</Kbd> to select multiple pages.</div>
              <div>Hover a page for quick actions.</div>
            </div>
          </div>
        </div>

        {/* Canvas */}
        <div style={{ flex: 1, overflow: 'auto', padding: '24px 32px 40px',
          background: `repeating-linear-gradient(135deg, var(--paper-2), var(--paper-2) 10px, oklch(0.95 0.005 80) 10px, oklch(0.95 0.005 80) 11px)` }}>
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(130px, 1fr))',
            gap: 18,
          }}>
            {pages.map((p, i) => (
              <React.Fragment key={p.id}>
                {dragOverIdx === i && <DropGap />}
                <PageCard
                  page={p} index={i}
                  selected={selectedIds.has(p.id)}
                  onClick={(e) => togglePage(p.id, e)}
                  onRotate={() => rotate(p.id)}
                  onDuplicate={() => duplicate(p.id)}
                  onRemove={() => removePage(p.id)}
                  onDragStart={() => onDragStart(i)}
                  onDragOver={(e) => onDragOver(e, i)}
                  onDrop={() => onDrop(i)}
                />
              </React.Fragment>
            ))}
            {dragOverIdx === pages.length && <DropGap />}
          </div>
        </div>

        {/* Right rail — save */}
        <div style={{ width: 300, flexShrink: 0, borderLeft: '1px solid var(--rule)',
          background: 'var(--paper)', overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Document</Label>
            <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Stat label="Total pages" value={pages.length} />
              <Stat label="Sources" value={sources.length} />
              <Stat label="Est. size" value={`${(pages.length * 0.11).toFixed(1)} MB`} />
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Page size</Label>
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
              {['A4', 'Letter', 'A3', 'Match source'].map((o, i) => (
                <button key={o} style={{
                  padding: '7px 10px', fontSize: 12, borderRadius: 6,
                  border: `1px solid ${i === 3 ? 'var(--ink-2)' : 'var(--rule)'}`,
                  background: i === 3 ? 'var(--paper-2)' : 'var(--paper)',
                  color: 'var(--ink-2)', cursor: 'pointer', textAlign: 'left',
                }}>{o}</button>
              ))}
            </div>
          </div>

          <div style={{ padding: 24, flex: 1 }}>
            <Label>Save as</Label>
            <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Input prefix={<IconFile size={14} />} value={fileName} onChange={(e) => setFileName(e.target.value)} />
              <Input prefix={<IconFolder size={14} />} value="~/Documents/" readOnly />
            </div>
          </div>

          <div style={{ padding: 20, borderTop: '1px solid var(--rule)', background: 'var(--paper-2)',
            display: 'flex', gap: 8 }}>
            <Button variant="ghost" style={{ flex: 1 }}>Cancel</Button>
            <Button variant="accent" style={{ flex: 2, justifyContent: 'center' }} icon={<IconCheck size={14} />}>
              Save {pages.length} pages
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function DropGap() {
  return <div style={{
    aspectRatio: '0.77', border: '1.5px dashed var(--accent)',
    background: 'oklch(0.58 0.17 30 / 0.04)', borderRadius: 4,
  }} />;
}

function PageCard({ page, index, selected, onClick, onRotate, onDuplicate, onRemove, onDragStart, onDragOver, onDrop }) {
  const [hover, setHover] = React.useState(false);
  const lines = [0.75, 0.9, 0.6, 0.88, 0.5, 0.82, 0.7];
  return (
    <div
      draggable
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        position: 'relative', aspectRatio: '0.77',
        background: 'white', borderRadius: 4,
        boxShadow: selected
          ? '0 0 0 2px var(--accent), 0 6px 16px -4px oklch(0.55 0.17 30 / 0.4)'
          : '0 1px 0 oklch(0.2 0.01 60 / 0.05), 0 4px 12px -4px oklch(0.2 0.01 60 / 0.12)',
        cursor: 'grab', transition: 'all 140ms ease',
        transform: hover && !selected ? 'translateY(-2px)' : 'none',
        overflow: 'hidden',
      }}
    >
      <div style={{
        position: 'absolute', inset: 0,
        transform: `rotate(${page.rot}deg)`, transformOrigin: 'center',
        transition: 'transform 250ms ease',
        padding: '12% 10%',
        display: 'flex', flexDirection: 'column', gap: 3,
      }}>
        {lines.map((w, i) => (
          <div key={i} style={{
            height: 1.6, borderRadius: 1, width: `${w * 100}%`,
            background: 'oklch(0.85 0.005 80)',
          }} />
        ))}
        <div style={{ height: '12%', marginTop: 4, background: toneColor(page.tone), opacity: 0.5, borderRadius: 2 }} />
        {[0.7, 0.9, 0.6].map((w, i) => (
          <div key={i} style={{ height: 1.6, borderRadius: 1, width: `${w * 100}%`, background: 'oklch(0.85 0.005 80)' }} />
        ))}
      </div>

      {/* top accent */}
      <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: 3,
        background: toneColor(page.tone) }} />

      {/* hover quick actions */}
      <div style={{
        position: 'absolute', top: 4, right: 4,
        display: 'flex', gap: 2,
        opacity: hover ? 1 : 0, transition: 'opacity 120ms',
      }}>
        <QuickAction title="Rotate" icon={<IconRotate size={12} />} onClick={(e) => { e.stopPropagation(); onRotate(); }} />
        <QuickAction title="Duplicate" icon={<IconDuplicate size={12} />} onClick={(e) => { e.stopPropagation(); onDuplicate(); }} />
        <QuickAction title="Remove" icon={<IconX size={12} />} onClick={(e) => { e.stopPropagation(); onRemove(); }} />
      </div>

      {/* footer */}
      <div className="mono" style={{
        position: 'absolute', bottom: 0, left: 0, right: 0,
        padding: '3px 6px', fontSize: 9.5, color: 'var(--ink-4)',
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        background: 'linear-gradient(to top, oklch(1 0 0 / 0.9), oklch(1 0 0 / 0))',
      }}>
        <span style={{ fontWeight: 500, color: selected ? 'var(--accent)' : 'var(--ink-3)' }}>
          {String(index + 1).padStart(2, '0')}
        </span>
        <span style={{ fontSize: 9, opacity: 0.6, maxWidth: '65%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {page.src.replace('.pdf', '')}·{page.page}
        </span>
      </div>
    </div>
  );
}

function QuickAction({ icon, onClick, title }) {
  return (
    <button title={title} onClick={onClick} style={{
      width: 20, height: 20, borderRadius: 4,
      background: 'oklch(1 0 0 / 0.92)', backdropFilter: 'blur(4px)',
      border: '1px solid var(--rule)', cursor: 'pointer',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      color: 'var(--ink-2)',
    }}>{icon}</button>
  );
}

Object.assign(window, { ViewCustom });
