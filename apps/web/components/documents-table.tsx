import { FileText } from "lucide-react";
import Link from "next/link";
import { EmptyState, StatusBadge, formatBytes, formatDate } from "./ui";
import type { Document } from "@/lib/api";

export function DocumentsTable({ documents, selectable=false, selected=[], onSelect }: { documents:Document[];selectable?:boolean;selected?:string[];onSelect?:(id:string,checked:boolean)=>void }) {
  if (!documents.length) return <EmptyState title="No documents found" detail="Upload a document or adjust your filters."/>;
  return <div className="table-wrap"><table className="table"><thead><tr>{selectable&&<th aria-label="Select"/>}<th>Document</th><th>Schema</th><th>Status</th><th>Confidence</th><th>Uploaded</th><th/></tr></thead><tbody>{documents.map(doc=><tr key={doc.id}>{selectable&&<td><input className="check" type="checkbox" checked={selected.includes(doc.id)} onChange={e=>onSelect?.(doc.id,e.target.checked)}/></td>}<td><div style={{display:"flex",gap:10,alignItems:"center"}}><span className="metric-icon" style={{margin:0,width:34,height:34}}><FileText size={16}/></span><div><strong>{doc.filename}</strong><div className="small subtle">{formatBytes(doc.file_size)}{doc.page_count?` · ${doc.page_count} page${doc.page_count===1?"":"s"}`:""}</div></div></div></td><td>{doc.schema_name}</td><td><StatusBadge status={doc.status}/></td><td>{doc.overall_confidence==null?"—":`${Math.round(doc.overall_confidence*100)}%`}</td><td className="subtle">{formatDate(doc.created_at)}</td><td><Link className="btn btn-ghost" href={`/documents/${doc.id}`}>Open</Link></td></tr>)}</tbody></table></div>;
}
