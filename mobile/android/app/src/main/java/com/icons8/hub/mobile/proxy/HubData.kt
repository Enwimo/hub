package com.icons8.hub.mobile.proxy

import android.content.Context
import java.io.File

/**
 * Where each hub's page keeps what it asks the phone to keep (DataStore, spec d3626933 §5): a folder of its own under
 * noBackupFilesDir (never in a backup or a transfer to another phone), sealed with the hub's key of the Keystore
 * (DataKeys). Forgetting a hub drops the key first — what is left on the disk opens no more — then the folder; a folder
 * a forgetting could not delete goes at the next start (wipeLeft).
 */
object HubData {
    private fun root(context: Context) = File(context.noBackupFilesDir, "hub-data")

    fun dir(context: Context, route: String) = File(root(context), route)

    /** The hub's store; null — its key could not be made (the page keeps nothing on the phone then). */
    fun of(context: Context, route: String): DataStore? = DataKeys.of(route)?.let { DataStore(dir(context, route), it) }

    fun forget(context: Context, route: String) {
        DataKeys.forget(route)
        dir(context, route).deleteRecursively()
    }

    /** The folders of hubs this phone no longer has (`paired` says which it has): their keys and folders go. */
    fun wipeLeft(context: Context, paired: (String) -> Boolean) {
        for (d in root(context).listFiles() ?: return) if (d.isDirectory && !paired(d.name)) forget(context, d.name)
    }
}
