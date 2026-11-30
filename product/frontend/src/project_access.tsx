import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

type Member = { subject: string; role: string; display_name: string };
type Access = { restricted: boolean; version: number; members: Member[]; can_manage: boolean; effective_role: string };
export function ProjectAccessEditor({ project, workspace, onChanged, onRoleChange }: { project: string; workspace: string; onChanged: () => void; onRoleChange?: (role: string) => void }) {
  const roleCallback = useRef(onRoleChange);
  roleCallback.current = onRoleChange;
  const [access, Access] = useState<Access | null>(null), [members, Members] = useState<Member[]>([]), [busy, Busy] = useState(false), [notice, Notice] = useState("");
  const [restricted, Restricted] = useState(false), [grants, Grants] = useState<Record<string, string>>({});
  useEffect(() => {
    Access(null); Notice("");
    if (!project || !workspace) return;
    const abort = new AbortController();
    api<Access>(`/v1/projects/${project}/access`, { signal: abort.signal })
      .then(async (value) => {
        const members = value.can_manage ? await api<Member[]>(`/v1/workspaces/${workspace}/members`, { signal: abort.signal }) : [];
        if (abort.signal.aborted) return;
        Access(value); roleCallback.current?.(value.effective_role); Members(members); Restricted(value.restricted); Grants(Object.fromEntries(value.members.map((member) => [member.subject, member.role])));
      })
      .catch((error) => { if (!abort.signal.aborted) Notice(error instanceof ApiError ? error.message : "Izin proyek gagal dimuat."); });
    return () => abort.abort();
  }, [project, workspace]);
  async function save() {
    if (!access) return;
    Busy(true); Notice("");
    try {
      const result = await api<Access>(`/v1/projects/${project}/access`, { method: "PUT", body: JSON.stringify({ expected_version: access.version, restricted, members: Object.entries(grants).filter(([, role]) => role).map(([subject, role]) => ({ subject, role })) }) });
      Access(result); roleCallback.current?.(result.effective_role); onChanged(); Notice("Izin proyek disimpan. Tautan dashboard mengikuti izin proyek ini.");
    } catch (error) { Notice(error instanceof ApiError ? error.message : "Izin gagal disimpan."); }
    finally { Busy(false); }
  }
  return <section className="v2-card" aria-label="Kontrol akses proyek">
    <h2>Anggota dan akses proyek</h2>
    <p>Pemilik workspace mempertahankan akses pemulihan. Izin proyek tidak memberikan akses workspace baru atau meningkatkan viewer workspace menjadi analyst.</p>
    {notice && <p role="status">{notice}</p>}
    {access && <>
      <p>Akses efektif Anda: {access.effective_role}</p>
      <label className="v2-checkbox"><input type="checkbox" checked={restricted} disabled={!access.can_manage || busy} onChange={(event) => Restricted(event.target.checked)} />Batasi proyek ke anggota terpilih</label>
      <p>{restricted ? "Anggota yang tidak dipilih tidak dapat mengakses proyek, dataset, model, dashboard atau hasilnya." : "Proyek mewarisi anggota dan peran workspace. Daftar pilihan diterapkan saat pembatasan diaktifkan."}</p>
      {members.map((member) => <label key={member.subject}>{member.display_name} · {member.role} workspace
        <select aria-label={`Izin proyek ${member.display_name}`} disabled={!access.can_manage || busy || member.role === "owner"} value={member.role === "owner" ? "owner" : grants[member.subject] ?? ""} onChange={(event) => Grants((previous) => ({ ...previous, [member.subject]: event.target.value }))}>
          {member.role === "owner" ? <option value="owner">Pemilik workspace — akses pemulihan</option> : <><option value="">Tidak diberi akses terbatas</option><option value="viewer">Viewer proyek</option><option value="analyst">Analyst proyek (dibatasi peran workspace)</option></>}
        </select>
      </label>)}
      {access.can_manage && <button className="primary-button" disabled={busy} onClick={() => void save()}>Simpan izin proyek</button>}
    </>}
  </section>;
}
