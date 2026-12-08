import { useEffect, useState } from "react";
import { api, type Appointment } from "@praxanto/api-client";
import { useSessionToken, withAuth } from "@praxanto/auth";

function Account() {
  const token = useSessionToken();
  const [appointments, setAppointments] = useState<Appointment[]>([]);

  useEffect(() => {
    token().then((t) => api<Appointment[]>("/appointments/mine", t)).then(setAppointments);
  }, []);

  return (
    <ul>
      {appointments.map((a) => (
        <li key={a.id}>
          {a.slot.startsAt} with {a.slot.practitioner} ({a.status})
          {a.invoiceUrl ? <a href={a.invoiceUrl}> invoice</a> : null}
        </li>
      ))}
    </ul>
  );
}

export const AccountPage = withAuth(Account);
