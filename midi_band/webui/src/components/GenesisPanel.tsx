import { useState } from "react";
import type { GenesisSettings, Status } from "../types";
import { api } from "../api";
import { fmtTime } from "../hooks";
import { useToast } from "./Toasts";

interface Props {
  status: Status | null;
  vgmMode: boolean;
  isHost: boolean;
  onChanged: () => void;
}

const LOOPS: { value: number; label: string }[] = [
  { value: 1, label: "1" },
  { value: 2, label: "2" },
  { value: 3, label: "3" },
  { value: 0, label: "Forever" },
];

export function GenesisPanel({ status, vgmMode, isHost, onChanged }: Props) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const g = status?.genesis;
  if (!g || !isHost) return null;

  async function set(patch: Partial<GenesisSettings>) {
    setBusy(true);
    try {
      await api.setGenesis(patch);
      onChanged();
    } catch (e: any) {
      toast.push(`genesis: ${e.message}`, "err");
    } finally {
      setBusy(false);
    }
  }

  const genesisMidi = !vgmMode && g.engine === "genesis";
  const showChip = vgmMode || genesisMidi;
  const playing = !!status?.playing || !!status?.paused;
  const meta = status?.vgm;

  return (
    <section className="genesis panel">
      {!vgmMode && (
        <div className="parsemode">
          <span className="parsemode__label">Synth</span>
          <button
            type="button"
            className={`parsemode__opt${g.engine !== "genesis" ? " is-on" : ""}`}
            disabled={busy}
            onClick={() => set({ engine: "soundfont" })}
            title="every bandmate plays through their own soundfont"
          >
            Soundfont
          </button>
          <button
            type="button"
            className={`parsemode__opt${g.engine === "genesis" ? " is-on" : ""}`}
            disabled={busy || !g.available}
            onClick={() => set({ engine: "genesis" })}
            title={
              g.available
                ? "every bandmate plays through an emulated YM2612 with the built in FM bank"
                : `unavailable: ${g.reason || "genesis player missing"}`
            }
          >
            Genesis FM
          </button>
        </div>
      )}

      {showChip && (
        <div className="parsemode">
          <span className="parsemode__label">Chip</span>
          <button
            type="button"
            className={`parsemode__opt${!g.ym3438 ? " is-on" : ""}`}
            disabled={busy}
            onClick={() => set({ ym3438: false })}
            title="the original Model 1 chip, gritty ladder distortion and all"
          >
            YM2612
          </button>
          <button
            type="button"
            className={`parsemode__opt${g.ym3438 ? " is-on" : ""}`}
            disabled={busy}
            onClick={() => set({ ym3438: true })}
            title="the cleaner YM3438 from later Model 2 consoles"
          >
            YM3438
          </button>
          <button
            type="button"
            className={`parsemode__opt${g.model1_lpf ? " is-on" : ""}`}
            disabled={busy}
            onClick={() => set({ model1_lpf: !g.model1_lpf })}
            title="low pass that copies the muffled output of a Model 1 console"
          >
            Model 1 filter
          </button>
        </div>
      )}

      {vgmMode && (
        <div className="parsemode">
          <span className="parsemode__label">Loops</span>
          {LOOPS.map((l) => (
            <button
              key={l.value}
              type="button"
              className={`parsemode__opt${g.loops === l.value ? " is-on" : ""}`}
              disabled={busy}
              onClick={() => set({ loops: l.value })}
              title={
                l.value === 0
                  ? "keeps looping until you hit stop"
                  : `play the loop ${l.value === 1 ? "once" : `${l.value} times`} then fade out`
              }
            >
              {l.label}
            </button>
          ))}
          {meta?.game && (
            <span className="genesis__meta">
              {meta.game}
              {meta.author ? ` · ${meta.author}` : ""}
              {!status?.looping && status?.duration ? ` · ${fmtTime(status.duration)}` : ""}
            </span>
          )}
        </div>
      )}

      {showChip && playing && <div className="genesis__hint">sound changes apply on the next play</div>}
    </section>
  );
}
