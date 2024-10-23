import axios, { type AxiosInstance } from "axios";

const base = process.env.NEXT_PUBLIC_API_URL ?? "";
export const api: AxiosInstance = axios.create({ baseURL: `${base}/api/v1`, withCredentials: true });
api.interceptors.response.use(r => r, async error => {
  const request = error.config;
  if (error.response?.status === 401 && request && !request._retry && !request.url?.includes("/auth/")) {
    request._retry = true;
    try { await axios.post<AuthResponse>(`${base}/api/v1/auth/refresh`, {}, { withCredentials: true }); return api(request); }
    catch { if (typeof window !== "undefined") window.location.href = "/login"; }
  }
  return Promise.reject(error);
});

export type Role = "admin" | "operator";
export type DocumentStatus = "uploaded" | "processing" | "extracted" | "review_required" | "reviewed" | "failed";
export interface Organization { id:string; name:string; slug:string }
export interface User { id:string; name:string; email:string; role:Role; email_verified:boolean; status:"active"|"locked"; created_at:string; organization:Organization }
export interface AuthResponse { access_token:string; expires_in:number; user:User; token_type:string }
export interface ItemField { type:"text"|"number"|"currency"|"date"|"boolean"; required?:boolean; label?:string; description?:string }
export interface FieldDefinition { id:string; name:string; label:string; type:"text"|"number"|"currency"|"date"|"boolean"|"array"; required:boolean; description?:string|null; item_schema?:Record<string,ItemField>|null }
export interface Schema { id:string; name:string; description?:string|null; extraction_hints?:string|null; status:"draft"|"active"|"archived"; field_definitions:FieldDefinition[]; max_pages:number; render_dpi:number; field_count:number; document_count:number; created_at:string; updated_at:string }
export interface Document { id:string; schema_id:string; schema_name:string; batch_id?:string|null; filename:string; file_size:number; mime_type:string; page_count?:number|null; status:DocumentStatus; overall_confidence?:number|null; low_confidence_count?:number|null; uploaded_by?:string|null; uploaded_by_name?:string|null; reviewed_by?:string|null; reviewed_by_name?:string|null; reviewed_at?:string|null; error_message?:string|null; processing_started_at?:string|null; processing_completed_at?:string|null; processing_seconds?:number|null; created_at:string; updated_at:string }
export interface DocumentList { items:Document[]; total:number; page:number; page_size:number }
export interface FieldMetadata { confidence?:number|null; raw_text?:string|null; low_confidence:boolean; error?:string|null; corrected?:boolean }
export interface Extraction { document_id:string; document_status:DocumentStatus; extraction_version:number; extracted_fields:Record<string,unknown>; field_metadata:Record<string,FieldMetadata>; human_corrections?:Record<string,unknown>|null; requires_review:boolean; notes?:string|null; model?:string|null; input_tokens:number; output_tokens:number; fields:FieldDefinition[]; confidence_threshold:number; created_at?:string|null; updated_at?:string|null }
export interface Dashboard { documents_total:number; processed_today:number; processed_this_month:number; review_queue:number; processing:number; failed:number; success_rate_30d?:number|null; avg_extraction_seconds?:number|null; recent_documents:Document[]; schemas:Array<{id:string;name:string;status:Schema["status"];document_count:number;field_count:number}> }
export interface Analytics { days:number; total_documents:number; success_rate?:number|null; avg_processing_seconds?:number|null; total_input_tokens:number; total_output_tokens:number; volume:Array<{date:string;total:number;extracted:number;review_required:number;reviewed:number;failed:number}>; by_schema:Array<{schema_id:string;schema_name:string;documents:number;success_rate?:number|null;avg_confidence?:number|null;avg_processing_seconds?:number|null;corrections:number}>; failing_fields:Array<{schema_name:string;field_name:string;field_label:string;low_confidence_count:number;correction_count:number;correction_rate:number}> }
export interface TeamMember { id:string;name:string;email:string;role:Role;email_verified:boolean;status:"active"|"locked";failed_logins:number;locked_until?:string|null;created_at:string }
export interface ApiKey { id:string;name:string;key_prefix:string;schema_id?:string|null;schema_name?:string|null;revoked:boolean;last_used_at?:string|null;created_at:string }

export const authApi = { login:(email:string,password:string)=>api.post<AuthResponse>("/auth/login",{email,password}), register:(payload:{organization_name:string;name:string;email:string;password:string})=>api.post<AuthResponse>("/auth/register",payload), me:()=>api.get<User>("/auth/me"), logout:()=>api.post("/auth/logout") };
export const schemasApi = { list:(status?:Schema["status"])=>api.get<Schema[]>("/schemas",{params:{status}}), get:(id:string)=>api.get<Schema>(`/schemas/${id}`), create:(payload:Partial<Schema>)=>api.post<Schema>("/schemas",payload), update:(id:string,payload:Partial<Schema>)=>api.patch<Schema>(`/schemas/${id}`,payload), publish:(id:string)=>api.post<Schema>(`/schemas/${id}/publish`), archive:(id:string)=>api.post<Schema>(`/schemas/${id}/archive`) };
export const documentsApi = { list:(params?:Record<string,unknown>)=>api.get<DocumentList>("/documents",{params}), get:(id:string)=>api.get<Document>(`/documents/${id}`), delete:(id:string)=>api.delete(`/documents/${id}`), presign:(schema_id:string,files:Array<{filename:string;content_type:string;size:number}>)=>api.post<{batch_id:string;uploads:Array<{index:number;filename:string;document_id:string;upload_url:string;headers:Record<string,string>;upload_token:string;expires_at:string}>}>("/documents/presign",{schema_id,files}), confirm:(upload_tokens:string[])=>api.post<{batch_id?:string;documents:Document[];rejected:Array<{filename:string;reason:string}>}>("/documents/confirm",{upload_tokens}), getBatch:(id:string)=>api.get<{batch_id:string;total:number;counts:Record<string,number>;completed:number;done:boolean;documents:Document[]}>(`/documents/batch/${id}`), download:(id:string)=>api.get<{url:string;expires_at:string;filename:string;mime_type:string}>(`/documents/${id}/download`) };
export const reviewApi = { extraction:(id:string)=>api.get<Extraction>(`/documents/${id}/extraction`), correct:(id:string,corrections:Record<string,unknown>)=>api.patch<Extraction>(`/documents/${id}/extraction`,{corrections}), mark:(id:string)=>api.post<Extraction>(`/documents/${id}/review`), reextract:(id:string)=>api.post(`/documents/${id}/reextract`), queue:()=>api.get<Array<Document & {age_hours:number;overdue:"none"|"warning"|"overdue"}>>("/review-queue"), bulk:(document_ids:string[])=>api.post<{reviewed:string[];skipped:string[]}>("/review-queue/bulk-review",{document_ids}) };
export const exportApi = { run:(payload:Record<string,unknown>)=>api.post<Blob>("/export",payload,{responseType:"blob"}) };
export const analyticsApi = { dashboard:()=>api.get<Dashboard>("/dashboard"), analytics:(days=30)=>api.get<Analytics>("/analytics",{params:{days}}) };
export const teamApi = { list:()=>api.get<TeamMember[]>("/settings/team"), create:(payload:{name:string;email:string;role:Role;password?:string})=>api.post<{member:TeamMember;temporary_password?:string}>("/settings/team",payload), update:(id:string,payload:{role?:Role;unlock?:boolean})=>api.patch<TeamMember>(`/settings/team/${id}`,payload), remove:(id:string)=>api.delete(`/settings/team/${id}`) };
export const apiKeysApi = { list:()=>api.get<ApiKey[]>("/api-keys"), create:(payload:{name:string;schema_id?:string})=>api.post<{api_key:ApiKey;key:string}>("/api-keys",payload), revoke:(id:string)=>api.delete(`/api-keys/${id}`) };
