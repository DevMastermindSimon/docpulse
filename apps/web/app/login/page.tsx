"use client";
import { useMutation } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import toast from "react-hot-toast";
import { AuthLayout } from "@/components/auth-layout";
import { SubmitButton } from "@/components/ui";
import { authApi } from "@/lib/api";
export default function LoginPage(){const router=useRouter();const[email,setEmail]=useState("admin@docpulse.dev");const[password,setPassword]=useState("Demo1234!");const login=useMutation({mutationFn:()=>authApi.login(email,password),onSuccess:()=>{router.push("/dashboard")},onError:()=>toast.error("Check your email and password.")});return <AuthLayout><p className="eyebrow">Welcome back</p><h1>Sign in to your workspace</h1><p className="subtle" style={{marginBottom:28}}>Review extractions, manage schemas, and keep document operations moving.</p><form className="form-stack" onSubmit={e=>{e.preventDefault();login.mutate()}}><label className="field"><span className="label">Email address</span><input className="input" type="email" autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)} required/></label><label className="field"><span className="label">Password</span><input className="input" type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} required/></label><SubmitButton pending={login.isPending}>Sign in <ArrowRight size={15}/></SubmitButton></form><p className="small subtle" style={{marginTop:22}}>New to DocPulse? <Link href="/register" style={{color:"var(--brand-dark)",fontWeight:700}}>Create a workspace</Link></p><div className="alert alert-info" style={{marginTop:24}}><strong>Demo:</strong> admin@docpulse.dev / Demo1234!</div></AuthLayout>}
