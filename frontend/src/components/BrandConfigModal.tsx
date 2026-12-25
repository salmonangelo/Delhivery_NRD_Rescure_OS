"use client";

import { useEffect, useState } from "react";
import { X, FloppyDisk } from "@phosphor-icons/react";
import { api } from "@/lib/api";
import type { BrandConfig } from "@/lib/types";

const ALL_ACTIONS = ["reattempt", "address_update", "prepaid", "rto"];
const ALL_LANGS = ["en", "hinglish", "hi", "ta"];

interface Props {
  open: boolean;
  onClose: () => void;
}

export function BrandConfigModal({ open, onClose }: Props) {
  const [brands, setBrands] = useState<BrandConfig[]>([]);
  const [savingBrand, setSavingBrand] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    api
      .listBrands()
      .then((res) => setBrands(res.data))
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load brands"));
  }, [open]);

  if (!open) return null;

  const updateLocal = (brand: string, patch: Partial<BrandConfig>) => {
    setBrands((prev) => prev.map((b) => (b.brand === brand ? { ...b, ...patch } : b)));
  };

  const toggleItem = (brand: string, key: "allowed_actions" | "languages", value: string) => {
    setBrands((prev) =>
      prev.map((b) => {
        if (b.brand !== brand) return b;
        const exists = b[key].includes(value);
        const next = exists ? b[key].filter((v) => v !== value) : [...b[key], value];
        return { ...b, [key]: next };
      })
    );
  };

  const handleSave = async (cfg: BrandConfig) => {
    setSavingBrand(cfg.brand);
    setError(null);
    try {
      const saved = await api.updateBrand(cfg);
      setBrands((prev) => prev.map((b) => (b.brand === saved.brand ? saved : b)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSavingBrand(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/30 backdrop-blur-[2px] flex items-center justify-center p-4">
      <div className="bg-white border border-[#DDE2E0] rounded-2xl w-full max-w-4xl max-h-[85dvh] flex flex-col shadow-xl">
        <div className="px-6 py-4 border-b border-[#E7ECEA] flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-[#11181C]">Per-Brand Rescue Policies</h2>
            <p className="text-xs text-[#5B6864]">
              Configure tone, allowed TMS actions, active languages, and voice fallback per pilot brand.
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-lg text-[#5B6864] hover:bg-[#F3F5F4] transition-colors"
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>

        {error && (
          <div className="mx-6 mt-4 px-3 py-2 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
            {error}
          </div>
        )}

        <div className="p-6 overflow-y-auto space-y-3">
          {brands.map((b) => (
            <div
              key={b.brand}
              className="border border-[#E5EAE8] rounded-xl p-4 bg-[#FAFBFB] grid grid-cols-1 md:grid-cols-12 gap-4 items-center"
            >
              <div className="md:col-span-3">
                <p className="text-sm font-semibold text-[#11181C]">{b.brand}</p>
                <select
                  value={b.tone}
                  onChange={(e) => updateLocal(b.brand, { tone: e.target.value })}
                  className="mt-1.5 w-full text-xs border border-[#D4DCD9] rounded-md px-2 py-1.5 bg-white"
                >
                  <option value="warm_concise">warm_concise</option>
                  <option value="friendly_polite">friendly_polite</option>
                  <option value="crisp_modern">crisp_modern</option>
                  <option value="empathetic_clear">empathetic_clear</option>
                  <option value="casual_respectful">casual_respectful</option>
                  <option value="professional_clear">professional_clear</option>
                </select>
              </div>

              <div className="md:col-span-4 space-y-1">
                <p className="text-[11px] font-mono uppercase text-[#6E7B77]">Allowed Actions</p>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_ACTIONS.map((act) => {
                    const active = b.allowed_actions.includes(act);
                    return (
                      <button
                        key={act}
                        type="button"
                        onClick={() => toggleItem(b.brand, "allowed_actions", act)}
                        className={`px-2 py-1 rounded text-[11px] font-mono border transition-colors ${
                          active
                            ? "bg-[#0F766E] text-white border-[#0F766E]"
                            : "bg-white text-[#5B6864] border-[#D4DCD9]"
                        }`}
                      >
                        {act}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="md:col-span-3 space-y-1">
                <p className="text-[11px] font-mono uppercase text-[#6E7B77]">Languages</p>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_LANGS.map((lg) => {
                    const active = b.languages.includes(lg);
                    return (
                      <button
                        key={lg}
                        type="button"
                        onClick={() => toggleItem(b.brand, "languages", lg)}
                        className={`px-2 py-1 rounded text-[11px] font-mono border transition-colors ${
                          active
                            ? "bg-[#11181C] text-white border-[#11181C]"
                            : "bg-white text-[#5B6864] border-[#D4DCD9]"
                        }`}
                      >
                        {lg}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="md:col-span-2 flex flex-col items-end gap-2">
                <label className="flex items-center gap-1.5 text-[11px] text-[#394542] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={b.voice_fallback_enabled}
                    onChange={(e) => updateLocal(b.brand, { voice_fallback_enabled: e.target.checked })}
                  />
                  Voice hook
                </label>
                <button
                  type="button"
                  onClick={() => handleSave(b)}
                  disabled={savingBrand === b.brand}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0F766E] text-white text-xs font-medium hover:bg-[#0D655E] disabled:opacity-50"
                >
                  <FloppyDisk size={14} />
                  {savingBrand === b.brand ? "Saving..." : "Save"}
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
