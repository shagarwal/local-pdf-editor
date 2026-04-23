/* Combine PDFs — list of files, reorderable, with drop zone */

function ViewCombine() {
  const [files, setFiles] = React.useState([
    { id: 1, name: 'Cover-Letter.pdf',        pages: 1,  size: '82 KB',   tone: 'warm', modified: 'Yesterday' },
    { id: 2, name: 'Chapter-01-Intro.pdf',    pages: 12, size: '1.4 MB',  tone: 'moss', modified: 'Oct 18' },
    { id: 3, name: 'Chapter-02-Methods.pdf',  pages: 18, size: '2.1 MB',  tone: 'cool', modified: 'Oct 18' },
    { id: 4, name: 'Appendix-A-Data.pdf',     pages: 6,  size: '3.6 MB',  tone: 'plum', modified: 'Oct 20' },
  ]);
  const [selected, setSelected] = React.useState(2);
  const [dragOver, setDragOver] = React.useState(false);
  const [fileName, setFileName] = React.useState('Thesis-Final-Bound.pdf');

  const totalPages = files.reduce((s, f) => s + f.pages, 0);
  const totalSize = files.reduce((s, f) => {
    const [n, u] = f.size.split(' '); return s + parseFloat(n) * (u === 'MB' ? 1024 : 1);
  }, 0);

  const move = (id, dir) => {
    const idx = files.findIndex((f) => f.id === id);
    const ni = idx + dir;
    if (ni < 0 || ni >= files.length) return;
    const next = [...files];
    [next[idx], next[ni]] = [next[ni], next[idx]];
    setFiles(next);
  };
  const remove = (id) => setFiles(files.filter((f) => f.id !== id));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <ToolHeader
        title="Combine PDFs"
        subtitle="Merge multiple PDFs into a single file. Drag to reorder — the first item becomes the cover."
        eyebrow="Tool"
      />
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        <div style={{ flex: 1, overflow: 'auto', padding: '24px 40px 28px' }}>
          {/* Drop zone */}
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); }}
            style={{
              border: `1.5px dashed ${dragOver ? 'var(--accent)' : 'var(--rule-2)'}`,
              background: dragOver ? 'oklch(0.58 0.17 30 / 0.04)' : 'var(--paper)',
              borderRadius: 12, padding: '28px 24px',
              display: 'flex', alignItems: 'center', gap: 20,
              transition: 'all 150ms ease',
            }}>
            <div style={{
              width: 48, height: 48, borderRadius: 10,
              background: 'var(--paper-2)', border: '1px solid var(--rule)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              color: 'var(--ink-2)',
            }}>
              <IconUpload size={20} />
            </div>
            <div style={{ flex: 1 }}>
              <div style={{ fontSize: 14, fontWeight: 550, color: 'var(--ink)' }}>
                Drop PDFs here, or <span style={{ color: 'var(--accent)', textDecoration: 'underline', cursor: 'pointer' }}>browse your files</span>
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--ink-3)', marginTop: 3 }}>
                PDF only · up to 100 MB each · unlimited files
              </div>
            </div>
            <Button variant="secondary" icon={<IconPlus size={13} />}>Add PDFs</Button>
          </div>

          {/* Stack header */}
          <div style={{
            marginTop: 26, marginBottom: 12,
            display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
          }}>
            <div>
              <div className="serif" style={{ fontSize: 22, fontStyle: 'italic' }}>Your stack</div>
              <div style={{ fontSize: 12, color: 'var(--ink-3)', marginTop: 2 }}>
                {files.length} files · {totalPages} pages · {(totalSize / 1024).toFixed(2)} MB combined
              </div>
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              <Button variant="ghost" size="sm">Sort A–Z</Button>
              <Button variant="ghost" size="sm" onClick={() => setFiles([])}>Clear all</Button>
            </div>
          </div>

          {/* File list */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {files.map((f, i) => (
              <FileRow key={f.id} file={f} index={i}
                selected={selected === f.id}
                onSelect={() => setSelected(f.id)}
                onMoveUp={() => move(f.id, -1)}
                onMoveDown={() => move(f.id, +1)}
                onRemove={() => remove(f.id)}
                isFirst={i === 0} isLast={i === files.length - 1}
              />
            ))}
          </div>
        </div>

        {/* Right rail — preview */}
        <div style={{
          width: 320, flexShrink: 0, borderLeft: '1px solid var(--rule)',
          background: 'var(--paper)', overflow: 'auto',
          display: 'flex', flexDirection: 'column',
        }}>
          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Preview spine</Label>
            <div style={{ marginTop: 14, height: 160, display: 'flex', alignItems: 'flex-end', gap: 2 }}>
              {files.map((f, i) => (
                <div key={f.id} title={f.name} style={{
                  flex: f.pages, height: `${60 + (f.pages / 20) * 40}%`, minHeight: 48,
                  background: toneColor(f.tone),
                  borderRadius: '3px 3px 0 0',
                  position: 'relative',
                  border: '1px solid oklch(0.2 0.01 60 / 0.08)',
                  borderBottom: 'none',
                }}>
                  <div className="mono" style={{
                    position: 'absolute', bottom: 8, left: 0, right: 0,
                    fontSize: 9.5, textAlign: 'center', color: 'var(--ink-2)',
                    writingMode: 'vertical-rl', transform: 'rotate(180deg)',
                    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                    maxHeight: '80%',
                  }}>{f.name.replace('.pdf', '')}</div>
                </div>
              ))}
            </div>
            <div style={{ height: 6, background: 'var(--ink)', borderRadius: '0 0 3px 3px' }} />
            <div style={{ marginTop: 10, fontSize: 11.5, color: 'var(--ink-4)', textAlign: 'center' }}>
              Order matches the final document.
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Options</Label>
            <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Toggle label="Add bookmarks per file" defaultChecked />
              <Toggle label="Include table of contents" />
              <Toggle label="Compress output" defaultChecked />
            </div>
          </div>

          <div style={{ padding: 24, flex: 1 }}>
            <Label>Save as</Label>
            <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Input prefix={<IconFile size={14} />} value={fileName} onChange={(e) => setFileName(e.target.value)} />
              <Input prefix={<IconFolder size={14} />} value="~/Documents/" readOnly
                suffix={<button style={{
                  padding: '6px 10px', fontSize: 12, color: 'var(--ink-3)',
                  background: 'transparent', cursor: 'pointer', borderLeft: '1px solid var(--rule)',
                }}>Browse</button>} />
            </div>
          </div>

          <div style={{ padding: 20, borderTop: '1px solid var(--rule)', background: 'var(--paper-2)', display: 'flex', gap: 8 }}>
            <Button variant="ghost" style={{ flex: 1 }}>Cancel</Button>
            <Button variant="accent" style={{ flex: 2, justifyContent: 'center' }} icon={<IconCombine size={14} />}>
              Combine {files.length} files
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function FileRow({ file, index, selected, onSelect, onMoveUp, onMoveDown, onRemove, isFirst, isLast }) {
  const [hover, setHover] = React.useState(false);
  return (
    <div
      onClick={onSelect}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        display: 'flex', alignItems: 'center', gap: 14,
        padding: '12px 14px', borderRadius: 10,
        background: selected ? 'var(--paper)' : 'var(--paper)',
        border: `1px solid ${selected ? 'var(--ink-2)' : 'var(--rule)'}`,
        boxShadow: selected ? '0 0 0 3px oklch(0.18 0.01 60 / 0.06), var(--shadow-sm)' : 'var(--shadow-sm)',
        cursor: 'grab', transition: 'all 120ms ease',
        animation: 'fadeIn 200ms ease both',
      }}>
      <div style={{ color: 'var(--ink-4)', display: 'flex', opacity: hover ? 1 : 0.5, transition: 'opacity 120ms' }}>
        <IconDrag size={16} />
      </div>
      <div className="mono" style={{
        fontSize: 11, color: 'var(--ink-4)', width: 22, textAlign: 'right',
      }}>{String(index + 1).padStart(2, '0')}</div>
      <PdfThumb size={34} tone={file.tone} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <PdfBadge />
          <div style={{ fontSize: 13.5, fontWeight: 500, letterSpacing: '-0.005em',
            overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {file.name}
          </div>
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--ink-4)', marginTop: 2, display: 'flex', gap: 8 }}>
          <span>{file.pages} pages</span>
          <span>·</span>
          <span>{file.size}</span>
          <span>·</span>
          <span>Modified {file.modified}</span>
        </div>
      </div>
      <div style={{
        display: 'flex', gap: 2,
        opacity: hover || selected ? 1 : 0.3,
        transition: 'opacity 120ms',
      }}>
        <IconButton title="Move up" icon={<IconArrowUp size={14} />}
          onClick={(e) => { e.stopPropagation(); onMoveUp(); }}
          style={{ opacity: isFirst ? 0.3 : 1 }} />
        <IconButton title="Move down" icon={<IconArrowDown size={14} />}
          onClick={(e) => { e.stopPropagation(); onMoveDown(); }}
          style={{ opacity: isLast ? 0.3 : 1 }} />
        <IconButton title="Remove" icon={<IconX size={14} />}
          onClick={(e) => { e.stopPropagation(); onRemove(); }} />
      </div>
    </div>
  );
}

function Toggle({ label, defaultChecked }) {
  const [on, setOn] = React.useState(!!defaultChecked);
  return (
    <button onClick={() => setOn(!on)} style={{
      display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%',
      padding: '2px 0', cursor: 'pointer',
    }}>
      <span style={{ fontSize: 12.5, color: 'var(--ink-2)' }}>{label}</span>
      <span style={{
        width: 28, height: 16, borderRadius: 8, position: 'relative',
        background: on ? 'var(--ink)' : 'var(--rule-2)',
        transition: 'background 160ms ease',
      }}>
        <span style={{
          position: 'absolute', top: 2, left: on ? 14 : 2,
          width: 12, height: 12, borderRadius: '50%', background: 'white',
          transition: 'left 160ms ease',
          boxShadow: '0 1px 2px oklch(0 0 0 / 0.2)',
        }} />
      </span>
    </button>
  );
}

function toneColor(t) {
  return {
    warm: 'oklch(0.88 0.06 60)',
    cool: 'oklch(0.85 0.05 220)',
    moss: 'oklch(0.84 0.06 150)',
    plum: 'oklch(0.84 0.06 330)',
  }[t] || 'oklch(0.85 0.01 80)';
}

Object.assign(window, { ViewCombine, Toggle, toneColor });
