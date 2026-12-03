"use client"

import { useQuery, useMutation, useQueryClient, keepPreviousData } from "@tanstack/react-query"
import { attendanceService, type AttendanceSessionCreateIn, type ManualAttendanceMarkIn } from "@/lib/api"

export function useActiveAttendanceSessions(division_id?: string, enabled = true) {
  return useQuery({
    queryKey: ["active-attendance-sessions", division_id],
    queryFn: () => attendanceService.getActiveSessions(division_id),
    enabled,
    staleTime: 15 * 1000,
    refetchInterval: enabled ? 20 * 1000 : false,
  })
}

export function useCreateAttendanceSessionMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (data: AttendanceSessionCreateIn) => attendanceService.createSession(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["active-attendance-sessions"] })
      queryClient.invalidateQueries({ queryKey: ["attendance-matrix"] })
    },
  })
}

export function useEndAttendanceSessionMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (sessionId: string) => attendanceService.endSession(sessionId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["active-attendance-sessions"] })
      queryClient.invalidateQueries({ queryKey: ["attendance-matrix"] })
    },
  })
}

export function useManualMarkAttendanceMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ sessionId, data }: { sessionId: string; data: ManualAttendanceMarkIn }) =>
      attendanceService.manualMark(sessionId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["attendance-matrix"] })
      queryClient.invalidateQueries({ queryKey: ["active-attendance-sessions"] })
      queryClient.invalidateQueries({ queryKey: ["member-events"] })
      queryClient.invalidateQueries({ queryKey: ["leaderboard"] })
    },
  })
}

export function useAttendanceMatrix(division_id?: string, days: number = 30, enabled = true) {
  return useQuery({
    queryKey: ["attendance-matrix", division_id, days],
    queryFn: () => attendanceService.getAttendanceMatrix(division_id, days),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 3 * 60 * 1000,
  })
}
