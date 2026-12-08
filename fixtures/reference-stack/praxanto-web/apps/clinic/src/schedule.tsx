import { useEffect, useState } from "react";
import { api, type Appointment } from "@praxanto/api-client";
import { useSessionToken, withAuth } from "@praxanto/auth";

function Schedule() {
  const token = useSessionToken();
  const [day, setDay] = useState<Appointment[]>([]);

  useEffect(() => {
    token().then((t) => api<Appointment[]>("/appointments/today", t)).then(setDay);
  }, []);

  return (
    <table>
      <tbody>
        {day.map((a) => (
          <tr key={a.id}>
            <td>{a.slot.startsAt}</td>
            <td>{a.slot.practitioner}</td>
            <td>{a.status}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export const SchedulePage = withAuth(Schedule);
