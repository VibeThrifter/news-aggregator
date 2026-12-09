"use client";

import { Fragment, useId, useState, type ReactNode } from "react";
import { ChevronDown, Search } from "lucide-react";
import useSWR from "swr";

import { ApiClientError, getAdminSettings, updateAdminSetting, type AdminSetting, type AdminSettingsGroup, type AdminSettingValue } from "@/lib/api";
import { filterGroups, groupSummary, parseNumber, withSettingValue } from "@/lib/admin-settings";

import { BUTTON_SECONDARY, INPUT, Toggle } from "./ui";

const CARD = "rounded-2xl border border-paper-300 bg-paper-50";
const NO_ANSWER = "Wijzigen lukte niet: de backend antwoordt niet.";

type Change = (setting: AdminSetting, value: AdminSettingValue) => void;

function CostTag({ cost }: { cost: AdminSetting["cost"] }) {
  if (cost === "gratis") return null;
  const tone = cost === "geld" ? "border-amber-300 bg-amber-50 text-amber-900" : "border-paper-300 bg-paper-100 text-ink-600";
  return (
    <span className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold ${tone}`}>
      {cost === "geld" ? "kost geld" : "kost tokens"}
    </span>
  );
}

/** A number or a line of text: typed first, sent with "Bewaar" or Enter. */
function DraftField({ setting, saving, onChange }: { setting: AdminSetting; saving: boolean; onChange: Change }) {
  const numeric = setting.kind === "number";
  const [draft, setDraft] = useState(String(setting.value ?? ""));
  const [refused, setRefused] = useState<string | null>(null);
  const changed = draft.trim() !== String(setting.value ?? "");

  const save = () => {
    if (!changed || saving) return;
    if (numeric) {
      const parsed = parseNumber(draft, setting);
      if (parsed.error !== undefined) {
        setRefused(parsed.error);
        return;
      }
      setRefused(null);
      onChange(setting, parsed.value);
      return;
    }
    onChange(setting, draft.trim());
  };

  return (
    <div className="space-y-1">
      <form
        className="flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        <input
          type={numeric ? "number" : "text"}
          inputMode={numeric ? (setting.integer ? "numeric" : "decimal") : undefined}
          min={numeric ? (setting.minimum ?? undefined) : undefined}
          max={numeric ? (setting.maximum ?? undefined) : undefined}
          step={numeric ? (setting.integer ? 1 : "any") : undefined}
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value);
            setRefused(null);
          }}
          disabled={!setting.editable || saving}
          aria-label={setting.label}
          className={`${INPUT} ${numeric ? "max-w-[9rem]" : ""}`}
        />
        {changed && setting.editable ? (
          <button type="submit" disabled={saving} className={`${BUTTON_SECONDARY} shrink-0`}>
            {saving ? "Bezig…" : "Bewaar"}
          </button>
        ) : null}
      </form>
      {refused ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          {refused}
        </p>
      ) : null}
    </div>
  );
}

function ChoiceField({ setting, saving, onChange }: { setting: AdminSetting; saving: boolean; onChange: Change }) {
  const choices = setting.choices ?? [];
  // A stored value outside the list still shows, so nothing looks unset
  const shown = typeof setting.value === "string" && setting.value && !choices.includes(setting.value) ? [...choices, setting.value] : choices;
  return (
    <div role="group" aria-label={setting.label} className="flex flex-wrap gap-1.5">
      {shown.map((choice) => {
        const active = setting.value === choice;
        return (
          <button
            key={choice}
            type="button"
            aria-pressed={active}
            disabled={!setting.editable || saving}
            onClick={() => (active ? undefined : onChange(setting, choice))}
            className={`inline-flex min-h-[36px] items-center rounded-full border px-3.5 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
              active ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
            }`}
          >
            {choice.charAt(0).toUpperCase() + choice.slice(1)}
          </button>
        );
      })}
    </div>
  );
}

function SettingRow({ setting, saving, error, onChange }: { setting: AdminSetting; saving: boolean; error?: string; onChange: Change }) {
  const isSwitch = setting.kind === "switch";
  const on = setting.value === true;
  const text = (
    <>
      {setting.description ? <p className="text-sm text-ink-600">{setting.description}</p> : null}
      {setting.note ? <p className="text-sm text-ink-500">{setting.note}</p> : null}
    </>
  );
  const failure = error ? (
    <p role="alert" className="text-sm font-medium text-red-700">
      {error}
    </p>
  ) : null;

  if (isSwitch) {
    return (
      <li className="flex items-start gap-3 py-3">
        <span className="pt-0.5">
          <Toggle checked={on} onChange={(value) => onChange(setting, value)} disabled={!setting.editable || saving} label={setting.label} />
        </span>
        <div className="min-w-0 flex-1 space-y-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium text-ink-800">
            {setting.label}
            <span className="text-xs font-normal text-ink-500">{on ? "aan" : "uit"}</span>
            <CostTag cost={setting.cost} />
          </p>
          {text}
          {failure}
        </div>
      </li>
    );
  }

  return (
    <li className="space-y-2 py-3">
      <div className="space-y-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium text-ink-800">
          {setting.label}
          <CostTag cost={setting.cost} />
        </p>
        {text}
      </div>
      {setting.kind === "choice" ? (
        <ChoiceField setting={setting} saving={saving} onChange={onChange} />
      ) : (
        // A value that came back from the backend starts the field again
        <DraftField key={String(setting.value)} setting={setting} saving={saving} onChange={onChange} />
      )}
      {failure}
    </li>
  );
}

function SettingList({ settings, saving, errors, onChange }: { settings: AdminSetting[]; saving: Set<string>; errors: Record<string, string>; onChange: Change }) {
  if (settings.length === 0) return null;
  return (
    <ul className="divide-y divide-paper-200">
      {settings.map((setting) => (
        <SettingRow key={setting.key} setting={setting} saving={saving.has(setting.key)} error={errors[setting.key]} onChange={onChange} />
      ))}
    </ul>
  );
}

function GroupCard({
  group,
  searching,
  slot,
  saving,
  errors,
  onChange,
}: {
  group: AdminSettingsGroup;
  searching: boolean;
  slot?: ReactNode;
  saving: Set<string>;
  errors: Record<string, string>;
  onChange: Change;
}) {
  const id = useId();
  const [chosen, setChosen] = useState(false);
  const [advancedChosen, setAdvancedChosen] = useState(false);
  const open = searching || chosen;
  const summary = groupSummary(group);
  const basic = group.settings.filter((setting) => !setting.advanced);
  const advanced = group.settings.filter((setting) => setting.advanced);
  const advancedOpen = searching || advancedChosen;

  return (
    <section aria-labelledby={`${id}-title`} className={CARD}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={`${id}-body`}
        onClick={() => setChosen(!open)}
        disabled={searching}
        className="flex w-full items-center gap-3 rounded-2xl p-5 text-left transition-colors hover:bg-paper-100 disabled:hover:bg-transparent"
      >
        <span className="min-w-0 flex-1">
          <span id={`${id}-title`} className="block font-serif text-lg font-bold text-ink-900">
            {group.title}
          </span>
          {group.subtitle ? <span className="mt-0.5 block text-sm text-ink-500">{group.subtitle}</span> : null}
        </span>
        {summary ? <span className="shrink-0 whitespace-nowrap text-sm text-ink-500">{summary}</span> : null}
        {searching ? null : (
          <ChevronDown size={20} aria-hidden="true" className={`shrink-0 text-ink-400 transition-transform ${open ? "rotate-180" : ""}`} />
        )}
      </button>
      {open ? (
        <div id={`${id}-body`} className="space-y-4 border-t border-paper-200 px-5 pb-5 pt-4">
          {slot}
          <SettingList settings={basic} saving={saving} errors={errors} onChange={onChange} />
          {advanced.length > 0 ? (
            <div className="space-y-1">
              {searching ? null : (
                <button
                  type="button"
                  aria-expanded={advancedOpen}
                  aria-controls={`${id}-advanced`}
                  onClick={() => setAdvancedChosen(!advancedOpen)}
                  className="inline-flex min-h-[40px] items-center gap-1.5 text-sm font-semibold text-ink-700 hover:text-ink-900"
                >
                  Geavanceerd
                  <span className="font-normal text-ink-500">{advanced.length}</span>
                  <ChevronDown size={16} aria-hidden="true" className={`text-ink-400 transition-transform ${advancedOpen ? "rotate-180" : ""}`} />
                </button>
              )}
              {advancedOpen ? (
                <div id={`${id}-advanced`}>
                  <SettingList settings={advanced} saving={saving} errors={errors} onChange={onChange} />
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

/**
 * Instellingen (INFRA-4): every setting of the backend, drawn from its register (`GET /admin/settings`).
 * `slots` puts an existing card at the top of a group (group key → node); without the backend the
 * slots stand on their own, because some of them (access codes) do not need it.
 */
export function SettingsPanel({ slots = {}, after }: { slots?: Record<string, ReactNode>; after?: ReactNode }) {
  const { data, error, isLoading, mutate } = useSWR("admin-settings", getAdminSettings, { revalidateOnFocus: true });
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, string>>({});

  const put = (key: string, value: AdminSettingValue) => mutate((current) => (current ? withSettingValue(current, key, value) : current), { revalidate: false });

  const change: Change = async (setting, value) => {
    const { key, value: previous } = setting;
    setErrors((current) => {
      const { [key]: _gone, ...rest } = current;
      return rest;
    });
    setSaving((current) => new Set(current).add(key));
    void put(key, value);
    try {
      const saved = await updateAdminSetting(key, value);
      await put(key, saved.value);
    } catch (err) {
      await put(key, previous);
      const message = err instanceof ApiClientError && err.payload?.message ? err.payload.message : NO_ANSWER;
      setErrors((current) => ({ ...current, [key]: message }));
    } finally {
      setSaving((current) => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
    }
  };

  const searching = query.trim() !== "";
  const groups = data ? filterGroups(data.groups, query) : [];
  const known = new Set(data?.groups.map((group) => group.key) ?? []);
  // A slot whose group the backend does not give (or no backend at all) still shows
  const loose = Object.entries(slots).filter(([key]) => !known.has(key));

  return (
    <div className="space-y-6">
      {data ? (
        <label className="relative block">
          <span className="sr-only">Zoek een instelling</span>
          <Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-400" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Zoek een instelling"
            className={`${INPUT} pl-10`}
          />
        </label>
      ) : null}

      {isLoading ? <p className="text-sm text-ink-500">Laden…</p> : null}
      {error && !data ? <p className="text-sm text-ink-500">De backend is niet bereikbaar.</p> : null}

      {groups.map((group) => (
        <GroupCard
          key={group.key}
          group={group}
          searching={searching}
          slot={searching ? undefined : slots[group.key]}
          saving={saving}
          errors={errors}
          onChange={change}
        />
      ))}
      {data && searching && groups.length === 0 ? <p className="text-sm text-ink-500">Geen instelling gevonden.</p> : null}

      {searching ? null : loose.map(([key, node]) => <Fragment key={key}>{node}</Fragment>)}
      {after}
    </div>
  );
}
