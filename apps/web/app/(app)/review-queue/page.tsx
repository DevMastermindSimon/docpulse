"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { DocumentsTable } from "@/components/documents-table";
import { ErrorState, LoadingBlock, PageHeader } from "@/components/ui";
import { reviewApi } from "@/lib/api";
import { useState } from "react";
export default function ReviewQueue(){const[selected,setSelected]=useState<string[]>([]);const qc=useQueryClient();const q=useQuery({queryKey:["review-queue"],queryFn:async()=>(await reviewApi.queue()).data});const bulk=useMutation({mutationFn:()=>reviewApi.bulk(selected),onSuccess:r=>{toast.success(`${r.data.reviewed.length} documents reviewed`);setSelected([]);qc.invalidateQueries({queryKey:["review-queue"]})}});return <div className="page"><PageHeader eyebrow="Human-in-the-loop" title="Review queue" description="Oldest uncertain extractions appear first so nothing slips through." action={<button className="btn btn-primary" disabled={!selected.length||bulk.isPending} onClick={()=>bulk.mutate()}>Mark selected reviewed ({selected.length})</button>}/><div className="card">{q.isLoading?<div style={{padding:20}}><LoadingBlock/></div>:q.isError?<div style={{padding:20}}><ErrorState/></div>:<><div className="section-head"><h2>{q.data?.length??0} awaiting review</h2><span className="small subtle">Confidence below threshold or required data missing</span></div><DocumentsTable selectable documents={q.data??[]} selected={selected} onSelect={(id,checked)=>setSelected(v=>checked?[...v,id]:v.filter(x=>x!==id))}/></>}</div></div>}
