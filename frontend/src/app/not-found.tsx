export default function NotFound() {
  return (
    <main className="mx-auto max-w-md px-6 pt-32 text-center">
      <h1 className="text-2xl font-bold">There's no page here</h1>
      <p className="mt-2 text-muted">The match is still on, though.</p>
      <a href="/" className="btn btn-main mt-6">
        Go to the live match
      </a>
    </main>
  );
}
