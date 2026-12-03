import { apiFetch } from "../client"
import type {
  AttendanceMatrixOut,
  AttendanceSessionCreateIn,
  AttendanceSessionOut,
  ManualAttendanceMarkIn,
  PointEventOut,
} from "../types"

export const attendanceService = {
  createSession: async (data: AttendanceSessionCreateIn): Promise<AttendanceSessionOut> => {
    return apiFetch<AttendanceSessionOut>("/attendance-sessions", {
      method: "POST",
      body: JSON.stringify(data),
    })
  },

  getActiveSessions: async (division_id?: string): Promise<AttendanceSessionOut[]> => {
    return apiFetch<AttendanceSessionOut[]>("/attendance-sessions/active", {
      params: division_id ? { division_id } : undefined,
    })
  },

  endSession: async (sessionId: string): Promise<AttendanceSessionOut> => {
    return apiFetch<AttendanceSessionOut>(`/attendance-sessions/${sessionId}/end`, {
      method: "POST",
    })
  },

  manualMark: async (sessionId: string, data: ManualAttendanceMarkIn): Promise<PointEventOut> => {
    return apiFetch<PointEventOut>(`/attendance-sessions/${sessionId}/manual-mark`, {
      method: "POST",
      body: JSON.stringify(data),
    })
  },

  getAttendanceMatrix: async (division_id?: string, days: number = 30): Promise<AttendanceMatrixOut> => {
    const params: Record<string, string | number> = { days }
    if (division_id && division_id !== "all") {
      params.division_id = division_id
    }
    return apiFetch<AttendanceMatrixOut>("/attendance-sessions/matrix", {
      params,
    })
  },
}

