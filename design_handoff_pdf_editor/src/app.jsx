/* App shell — sidebar + routed view */

function App() {
  const [active, setActive] = React.useState(() => {
    try { return localStorage.getItem('folio:tool') || 'extract'; } catch { return 'extract'; }
  });
  React.useEffect(() => {
    try { localStorage.setItem('folio:tool', active); } catch {}
  }, [active]);

  const recent = [
    { name: 'Q4-Investor-Report.pdf', time: '2m' },
    { name: 'Thesis-Draft-v7.pdf',    time: '1h' },
    { name: 'Scan-Batch-Oct.pdf',     time: 'Yesterday' },
    { name: 'Contract-Signed.pdf',    time: '3d' },
  ];

  const views = {
    extract: <ViewExtract />,
    combine: <ViewCombine />,
    custom:  <ViewCustom />,
    convert: <ViewConvert />,
  };

  return (
    <div style={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
      <Sidebar active={active} setActive={setActive} recent={recent} />
      <main style={{
        flex: 1, height: '100vh', overflow: 'hidden',
        background: 'var(--paper-2)', display: 'flex', flexDirection: 'column',
        animation: 'fadeIn 250ms ease',
      }} key={active}>
        {views[active]}
      </main>
    </div>
  );
}

const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(<App />);
