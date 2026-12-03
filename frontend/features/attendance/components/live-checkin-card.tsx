"use client"

import { useEffect, useState } from "react"
import { toast } from "sonner"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { useActiveAttendanceSessions, useCreateClaimMutation } from "@/lib/hooks/use-queries"
import { useQueryClient } from "@tanstack/react-query"
import type { AttendanceSessionOut } from "@/lib/api/types"
import { CheckCircle2, Clock, Globe, KeyRound, Radio } from "lucide-react"

interface LiveCheckinCardProps {
  currentUser: {
    id: string
    divisionId?: string | null
    secondaryDivisionId?: string | null
  }
  checkedInSessionIds: Set<string>
}

function SessionCheckinRow({
  session,
  currentUser,
  isCheckedIn,
}: {
  session: AttendanceSessionOut
  currentUser: LiveCheckinCardProps["currentUser"]
  isCheckedIn: boolean
}) {
  const [pin, setPin] = useState("")
  const [timeLeft, setTimeLeft] = useState("")
  const createClaimMutation = useCreateClaimMutation()
  const queryClient = useQueryClient()

  useEffect(() => {
    const updateTimer = () => {
      const diff = new Date(session.expires_at).getTime() - Date.now()
      if (diff <= 0) {
        setTimeLeft("Expired")
        return
      }
      const mins = Math.floor(diff / 60000)
      const secs = Math.floor((diff % 60000) / 1000)
      setTimeLeft(`${mins}m ${secs < 10 ? "0" : ""}${secs}s`)
    }
    updateTimer()
    const interval = setInterval(updateTimer, 1000)
    return () => clearInterval(interval)
  }, [session.expires_at])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (pin.length !== 6) return
    try {
      await createClaimMutation.mutateAsync({
        task_id: session.task_id,
        reason: `Attended ${session.task_title || "Session"}`,
        division_id: session.division_id || currentUser.divisionId || currentUser.secondaryDivisionId || null,
        verification_code: pin,
      })
      setPin("")
      queryClient.invalidateQueries({ queryKey: ["attendance-matrix"] })
      queryClient.invalidateQueries({ queryKey: ["active-attendance-sessions"] })
      queryClient.invalidateQueries({ queryKey: ["member-events"] })
      toast.success("Attendance marked! Points have been credited.")
    } catch (err: any) {
      toast.error(err?.message || "Invalid or expired verification code.")
    }
  }

  return (
    <div className="rounded-xl border border-zinc-200/80 dark:border-white/10 bg-zinc-50/70 dark:bg-zinc-900/50 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div className="space-y-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
            {session.task_title || "Attendance Session"}
          </span>
          <Badge variant="outline" className="text-[10px] px-2 py-0.5 font-normal flex items-center gap-1">
            {(!session.division_id || session.division_name === "Club-wide") && (
              <Globe className="w-3 h-3 text-purple-500" />
            )}
            {session.division_name || "Club-wide"}
          </Badge>
        </div>
        <div className="flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400">
          <Clock className="h-3.5 w-3.5 text-zinc-400" />
          <span>
            Closes in <strong className="font-mono text-zinc-800 dark:text-zinc-200">{timeLeft || "..."}</strong>
          </span>
        </div>
      </div>

      {isCheckedIn ? (
        <div className="inline-flex items-center gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-4 py-2 text-xs font-semibold text-emerald-700 dark:text-emerald-300 self-start sm:self-auto">
          <CheckCircle2 className="h-4 w-4" />
          Checked In
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="flex items-center gap-2 w-full sm:w-auto">
          <div className="relative flex-1 sm:w-44">
            <KeyRound className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-zinc-400 pointer-events-none" />
            <Input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="6-digit PIN"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              className="pl-8 h-9 font-mono tracking-widest text-sm bg-white dark:bg-zinc-900"
            />
          </div>
          <Button
            type="submit"
            size="sm"
            disabled={pin.length !== 6 || createClaimMutation.isPending}
            className="h-9 bg-violet-600 hover:bg-violet-500 text-white shrink-0"
          >
            {createClaimMutation.isPending ? "Checking in..." : "Check In"}
          </Button>
        </form>
      )}
    </div>
  )
}

export function LiveCheckinCard({ currentUser, checkedInSessionIds }: LiveCheckinCardProps) {
  const { data: activeSessions = [] } = useActiveAttendanceSessions()

  // Show active sessions that the user didn't create themselves
  const checkableSessions = activeSessions.filter((s) => s.created_by !== currentUser.id)

  if (checkableSessions.length === 0) {
    return null
  }

  return (
    <Card className="border-violet-500/25 bg-white dark:bg-zinc-900/60 shadow-sm">
      <CardHeader className="pb-3">
        <div className="flex items-center gap-2">
          <CardTitle className="text-base font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-2">
            Live Session Check-In
            <Badge variant="outline" className="border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-mono text-[11px] flex items-center gap-1">
              <Radio className="h-3 w-3 animate-pulse" /> LIVE NOW
            </Badge>
          </CardTitle>
        </div>
        <CardDescription className="text-xs text-zinc-500 dark:text-zinc-400">
          Enter the 6-digit PIN from the lab whiteboard to mark your attendance. Having network issues? Ask the session host to mark you present.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        {checkableSessions.map((session) => (
          <SessionCheckinRow
            key={session.id}
            session={session}
            currentUser={currentUser}
            isCheckedIn={checkedInSessionIds.has(session.id)}
          />
        ))}
      </CardContent>
    </Card>
  )
}
