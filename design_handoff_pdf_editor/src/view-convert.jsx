/* Convert to PDF — drag in images/docs, output PDF */

function ViewConvert() {
  const [items, setItems] = React.useState([
    { id: 1, name: 'Scan-001.jpg',        type: 'image', size: '1.8 MB',  dim: '2480 × 3508' },
    { id: 2, name: 'Scan-002.jpg',        type: 'image', size: '2.1 MB',  dim: '2480 × 3508' },
    { id: 3, name: 'Invoice-Draft.docx',  type: 'word',  size: '48 KB',   dim: '—' },
    { id: 4, name: 'Receipt.png',         type: 'image', size: '420 KB',  dim: '1200 × 1600' },
  ]);
  const [pageSize, setPageSize] = React.useState('Letter');
  const [orientation, setOrientation] = React.useState('Portrait');
  const [margin, setMargin] = React.useState('Normal');
  const [fileName, setFileName] = React.useState('Combined-Scans.pdf');
  const [dragOver, setDragOver] = React.useState(false);

  const remove = (id) => setItems(items.filter((i) => i.id !== id));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <ToolHeader
        title="Convert to PDF"
        subtitle="Turn images, Word documents, and other files into a single PDF."
        eyebrow="Tool"
      />

      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        <div style={{ flex: 1, overflow: 'auto', padding: '24px 40px 28px' }}>
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); }}
            style={{
              border: `1.5px dashed ${dragOver ? 'var(--accent)' : 'var(--rule-2)'}`,
              background: dragOver ? 'oklch(0.58 0.17 30 / 0.04)' : 'var(--paper)',
              borderRadius: 12, padding: '32px 24px',
              display: 'flex', alignItems: 'center', gap: 24,
              transition: 'all 150ms ease',
            }}>
            <div style={{
              width: 56, height: 56, borderRadius: 12,
              background: 'var(--paper-2)', border: '1px solid var(--rule)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              color: 'var(--ink-2)',
            }}>
              <IconUpload size={22} />
            </div>
            <div style={{ flex: 1 }}>
              <div style={{ fontSize: 15, fontWeight: 550, color: 'var(--ink)', letterSpacing: '-0.01em' }}>
                Drop files to convert
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--ink-3)', marginTop: 3 }}>
                Images (.jpg, .png, .heic, .tif) · Word (.docx) · Rich text · Plain text
              </div>
            </div>
            <Button variant="secondary" icon={<IconPlus size={13} />}>Browse files</Button>
          </div>

          {/* File grid */}
          <div style={{ marginTop: 26, display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', marginBottom: 14 }}>
            <div>
              <div className="serif" style={{ fontSize: 22, fontStyle: 'italic' }}>Queue</div>
              <div style={{ fontSize: 12, color: 'var(--ink-3)', marginTop: 2 }}>
                {items.length} file{items.length === 1 ? '' : 's'} · will become {items.length} page{items.length === 1 ? '' : 's'}
              </div>
            </div>
          </div>

          <div style={{
            display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: 14,
          }}>
            {items.map((it, i) => (
              <ConvertCard key={it.id} item={it} index={i} onRemove={() => remove(it.id)} />
            ))}
            <button style={{
              aspectRatio: '1', border: '1.5px dashed var(--rule-2)',
              background: 'transparent', color: 'var(--ink-3)',
              borderRadius: 12, cursor: 'pointer',
              display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 6,
              fontSize: 12,
            }}>
              <IconPlus size={18} />
              Add file
            </button>
          </div>
        </div>

        {/* Right rail */}
        <div style={{ width: 320, flexShrink: 0, borderLeft: '1px solid var(--rule)',
          background: 'var(--paper)', overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Page size</Label>
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6 }}>
              {['Letter', 'A4', 'A3', 'Legal', 'A5', 'Custom'].map((o) => (
                <button key={o} onClick={() => setPageSize(o)} style={{
                  padding: '7px 8px', fontSize: 12, borderRadius: 6,
                  border: `1px solid ${pageSize === o ? 'var(--ink-2)' : 'var(--rule)'}`,
                  background: pageSize === o ? 'var(--paper-2)' : 'var(--paper)',
                  color: 'var(--ink-2)', cursor: 'pointer',
                }}>{o}</button>
              ))}
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Orientation</Label>
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
              {['Portrait', 'Landscape'].map((o) => (
                <button key={o} onClick={() => setOrientation(o)} style={{
                  padding: '10px 8px', fontSize: 12, borderRadius: 6,
                  border: `1px solid ${orientation === o ? 'var(--ink-2)' : 'var(--rule)'}`,
                  background: orientation === o ? 'var(--paper-2)' : 'var(--paper)',
                  color: 'var(--ink-2)', cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
                }}>
                  <div style={{
                    width: o === 'Portrait' ? 10 : 14,
                    height: o === 'Portrait' ? 14 : 10,
                    border: '1px solid var(--ink-3)', borderRadius: 1,
                  }} />
                  {o}
                </button>
              ))}
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Margins</Label>
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6 }}>
              {['None', 'Narrow', 'Normal', 'Wide'].map((o) => (
                <button key={o} onClick={() => setMargin(o)} style={{
                  padding: '7px 8px', fontSize: 12, borderRadius: 6,
                  border: `1px solid ${margin === o ? 'var(--ink-2)' : 'var(--rule)'}`,
                  background: margin === o ? 'var(--paper-2)' : 'var(--paper)',
                  color: 'var(--ink-2)', cursor: 'pointer',
                }}>{o}</button>
              ))}
            </div>
          </div>

          <div style={{ padding: 24, borderBottom: '1px solid var(--rule)' }}>
            <Label>Options</Label>
            <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Toggle label="Fit image to page" defaultChecked />
              <Toggle label="OCR scanned images" />
              <Toggle label="Compress output" defaultChecked />
            </div>
          </div>

          <div style={{ padding: 24, flex: 1 }}>
            <Label>Save as</Label>
            <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Input prefix={<IconFile size={14} />} value={fileName} onChange={(e) => setFileName(e.target.value)} />
              <Input prefix={<IconFolder size={14} />} value="~/Documents/" readOnly />
            </div>
          </div>

          <div style={{ padding: 20, borderTop: '1px solid var(--rule)', background: 'var(--paper-2)', display: 'flex', gap: 8 }}>
            <Button variant="ghost" style={{ flex: 1 }}>Cancel</Button>
            <Button variant="accent" style={{ flex: 2, justifyContent: 'center' }} icon={<IconConvert size={14} />}>
              Convert to PDF
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function ConvertCard({ item, index, onRemove }) {
  const [hover, setHover] = React.useState(false);
  const Ic = item.type === 'word' ? IconWord : item.type === 'image' ? IconImage : IconFile;
  const tone = item.type === 'word' ? 'cool' : item.type === 'image' ? 'warm' : 'moss';

  return (
    <div
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        background: 'var(--paper)', border: '1px solid var(--rule)',
        borderRadius: 10, overflow: 'hidden',
        boxShadow: hover ? 'var(--shadow-md)' : 'var(--shadow-sm)',
        transition: 'all 140ms ease',
        transform: hover ? 'translateY(-1px)' : 'none',
      }}>
      <div style={{
        aspectRatio: '1.1', background: toneColor(tone), opacity: 0.6,
        position: 'relative', display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <div style={{
          position: 'absolute', inset: 14,
          border: '1px solid oklch(0.2 0.01 60 / 0.1)', borderRadius: 3,
          background: 'oklch(1 0 0 / 0.6)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: 'var(--ink-2)',
        }}>
          <Ic size={28} sw={1.2} />
        </div>
        <div className="mono" style={{
          position: 'absolute', top: 8, left: 8,
          fontSize: 10, padding: '2px 6px', borderRadius: 3,
          background: 'oklch(0.2 0.01 60 / 0.75)', color: 'oklch(0.96 0.005 80)',
          letterSpacing: '0.03em',
        }}>{String(index + 1).padStart(2, '0')}</div>
        <button onClick={onRemove} style={{
          position: 'absolute', top: 6, right: 6,
          width: 22, height: 22, borderRadius: 4,
          background: 'oklch(1 0 0 / 0.9)', border: '1px solid var(--rule)',
          opacity: hover ? 1 : 0, transition: 'opacity 120ms',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: 'var(--ink-2)', cursor: 'pointer',
        }}><IconX size={12} /></button>
      </div>
      <div style={{ padding: '10px 12px' }}>
        <div style={{ fontSize: 12.5, fontWeight: 500, letterSpacing: '-0.005em',
          overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{item.name}</div>
        <div className="mono" style={{ fontSize: 10.5, color: 'var(--ink-4)', marginTop: 2 }}>
          {item.size} · {item.dim}
        </div>
      </div>
    </div>
  );
}

Object.assign(window, { ViewConvert });
