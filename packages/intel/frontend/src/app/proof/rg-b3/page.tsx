import RgB3ProofClient from '@/components/RgB3ProofClient';

export default async function RgB3ProofPage({
  searchParams,
}: {
  searchParams?: Promise<{ mode?: string }>;
}) {
  const resolved = searchParams ? await searchParams : {};
  const mode = resolved?.mode || 'markers';

  return <RgB3ProofClient mode={mode} />;
}
