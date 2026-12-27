'use client';

import type { MetadataVariantSet } from '@/lib/types';

interface MetadataVariantsPanelProps {
  variants?: MetadataVariantSet | null;
  selectedTitle?: string;
  selectedDescription?: string;
  selectedTags?: string[];
}

function VariantList({
  title,
  items,
  selectedValue,
}: {
  title: string;
  items: string[];
  selectedValue?: string;
}) {
  return (
    <div className="space-y-2">
      <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-[#a0a0b8]">{title}</h4>
      {items.length === 0 ? (
        <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-3 py-3 text-xs text-[#5a5a72]">
          No safe variants available yet.
        </div>
      ) : (
        <div className="max-h-52 space-y-2 overflow-y-auto pr-1">
          {items.map((item) => (
            <div
              key={`${title}-${item}`}
              className={`rounded-2xl border px-3 py-3 text-sm leading-relaxed ${
                item === selectedValue
                  ? 'border-sky-400/30 bg-sky-400/10 text-[#f0f8ff]'
                  : 'border-[#ffffff]/[0.06] bg-[#07111f]/60 text-[#bfd2e7]'
              }`}
            >
              <div className="flex items-center justify-between gap-3">
                <span>{item}</span>
                {item === selectedValue ? <span className="badge badge--accent">Selected</span> : null}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function MetadataVariantsPanel({
  variants,
  selectedTitle,
  selectedDescription,
  selectedTags,
}: MetadataVariantsPanelProps) {
  const selectedTagsKey = (selectedTags || []).join(', ');

  return (
    <div className="glass-card p-5 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="section-kicker">Metadata Variants</div>
          <h3 className="mt-2 text-lg font-semibold text-white">Safe posting copy</h3>
          <p className="mt-1 text-sm text-[#7b93ad]">
            Review title, description, and tag variants without dropping into raw artifact JSON.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {variants?.truth_safe_label ? <span className="badge badge--accent">{variants.truth_safe_label}</span> : null}
          {variants?.metadata_variant_quality_score != null ? (
            <span className="badge badge--accent">Quality {(variants.metadata_variant_quality_score * 100).toFixed(0)}%</span>
          ) : null}
        </div>
      </div>

      {variants?.rationale ? (
        <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-3 py-3 text-sm leading-relaxed text-[#bfd2e7]">
          {variants.rationale}
        </div>
      ) : null}

      <VariantList title="Title Variants" items={variants?.title_variants || []} selectedValue={selectedTitle} />
      <VariantList title="Description Variants" items={variants?.description_variants || []} selectedValue={selectedDescription} />

      <div className="space-y-2">
        <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-[#a0a0b8]">Tag Variants</h4>
        {(variants?.tag_variants || []).length === 0 ? (
          <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-3 py-3 text-xs text-[#5a5a72]">
            No tag variants available yet.
          </div>
        ) : (
          <div className="max-h-52 space-y-2 overflow-y-auto pr-1">
            {variants?.tag_variants.map((tags, index) => {
              const value = tags.join(', ');
              const isSelected = value === selectedTagsKey;
              return (
                <div
                  key={`tags-${index}`}
                  className={`rounded-2xl border px-3 py-3 ${
                    isSelected
                      ? 'border-sky-400/30 bg-sky-400/10'
                      : 'border-[#ffffff]/[0.06] bg-[#07111f]/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex flex-wrap gap-2">
                      {tags.map((tag) => (
                        <span key={tag} className="badge badge--accent">
                          {tag}
                        </span>
                      ))}
                    </div>
                    {isSelected ? <span className="badge badge--accent">Selected</span> : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {variants?.warnings?.length ? (
        <div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 px-3 py-3 text-xs text-amber-200">
          Safe wording status: {variants.warnings.join(' • ')}
        </div>
      ) : null}

      {variants?.blockers?.length ? (
        <div className="rounded-2xl border border-red-400/20 bg-red-400/10 px-3 py-3 text-xs text-red-200">
          Variant blockers: {variants.blockers.join(' • ')}
        </div>
      ) : null}
    </div>
  );
}
